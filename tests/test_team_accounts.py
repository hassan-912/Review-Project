"""Administrator-created accounts, username sign-in, free-form passwords and the history list."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import accounts


ADMIN=accounts.Actor('00000000-0000-0000-0000-000000000001','boss@example.com',True,'admin','boss')
SUPER=accounts.Actor('00000000-0000-0000-0000-000000000002','top@example.com',True,'super_admin','top')


@pytest.mark.parametrize('typed,stored',[('Salma Yousry','salma.yousry'),(' DALIA ','dalia'),('habiba','habiba')])
def test_typed_names_map_to_usernames(typed,stored):
    assert accounts.username_key(typed)==stored


def test_sign_in_by_username_looks_up_the_email(monkeypatch):
    database=Mock()
    database.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data=[{'email':'salma.yousry@mgvisa.invalid'}]
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    client=Mock();client.auth.sign_in_with_password.return_value=SimpleNamespace(session='S')
    assert accounts.sign_in(client,'Salma Yousry','REMGAP123#')=='S'
    database.table.return_value.select.return_value.eq.assert_called_with('username','salma.yousry')
    client.auth.sign_in_with_password.assert_called_with({'email':'salma.yousry@mgvisa.invalid','password':'REMGAP123#'})


def test_unknown_username_is_a_plain_login_failure(monkeypatch):
    database=Mock()
    database.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data=[]
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    with pytest.raises(accounts.AccountError,match='login_failed'):
        accounts.sign_in(Mock(),'nobody','abcdef')


@pytest.mark.parametrize('password',['abcdef','123456','aaaaaa','ABCDEF','!!!!!!'])
def test_any_six_character_password_can_be_chosen(monkeypatch,password):
    database=Mock()
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    monkeypatch.setattr(accounts,'verified_actor',lambda *a,**kw:ADMIN)
    monkeypatch.setattr(accounts,'auth_client',Mock)
    accounts.change_password(Mock(),object(),'old-one',password)
    database.auth.admin.update_user_by_id.assert_called_once_with(ADMIN.user_id,{'password':password})


def test_wrong_current_password_changes_nothing(monkeypatch):
    database=Mock()
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    monkeypatch.setattr(accounts,'verified_actor',lambda *a,**kw:ADMIN)
    checker=Mock();checker.return_value.auth.sign_in_with_password.side_effect=RuntimeError('bad')
    monkeypatch.setattr(accounts,'auth_client',checker)
    with pytest.raises(accounts.AccountError,match='current_password_wrong'):
        accounts.change_password(Mock(),object(),'wrong','abcdef')
    database.auth.admin.update_user_by_id.assert_not_called()


def test_admin_creates_an_active_user(monkeypatch):
    database=Mock()
    database.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data=[]
    database.auth.admin.create_user.return_value=SimpleNamespace(user=SimpleNamespace(id='new-id'))
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    monkeypatch.setattr(accounts,'verified_actor',lambda *a,**kw:ADMIN)
    assert accounts.create_team_account(Mock(),object(),'Bassem','123456')=='bassem'
    sent=database.auth.admin.create_user.call_args.args[0]
    assert sent['email']=='bassem@mgvisa.invalid' and sent['email_confirm'] and sent['user_metadata']=={'username':'bassem'}
    database.rpc.assert_called_with('set_team_approval',{'p_actor':ADMIN.user_id,'p_target':'new-id','p_approved':True})


def test_only_a_super_admin_creates_administrators(monkeypatch):
    database=Mock()
    database.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data=[]
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    monkeypatch.setattr(accounts,'verified_actor',lambda *a,**kw:ADMIN)
    with pytest.raises(accounts.AccountError,match='super_admin_required'):
        accounts.create_team_account(Mock(),object(),'newboss','abcdef','admin')
    database.auth.admin.create_user.assert_not_called()


def test_admin_cannot_reset_a_super_admin_password(monkeypatch):
    database=Mock()
    database.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data=[{'role':'super_admin'}]
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    monkeypatch.setattr(accounts,'verified_actor',lambda *a,**kw:ADMIN)
    with pytest.raises(accounts.AccountError,match='super_admin_required'):
        accounts.reset_team_password(Mock(),object(),SUPER.user_id,'abcdef')
    database.auth.admin.update_user_by_id.assert_not_called()


def test_history_groups_attempts_per_client_and_keeps_the_last_score():
    import app
    logs=[
        {'client_name':'Mona Ali:::Spain','score':71,'timestamp':'2026-12-01T08:00:00Z'},
        {'client_name':'mona  ali:::Spain','score':88,'timestamp':'2026-12-03T08:00:00Z'},
        {'client_name':'Mona Ali:::France','score':60,'timestamp':'2026-12-02T08:00:00Z'},
        {'client_name':'Omar:::Germany','score':None,'timestamp':'2026-11-20T08:00:00Z'},
    ]
    rows=app.history_rows(logs)
    assert [(r['client'],r['country'],r['attempts'],r['score']) for r in rows]==[
        ('Mona Ali','Spain',2,88.0),('Mona Ali','France',1,60.0),('Omar','Germany',1,None)]
    assert rows[0]['last'].day==3 and rows[0]['first'].day==1
