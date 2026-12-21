# MG document review toolkit

The user selected Impeccable, Emil Kowalski's design skills, Taste Skill, and Shannon on 2026-10-29. Claude-Mem and the LinkedIn agent are deferred.

- For existing review-screen improvements, use `C:/Users/Menna/.codex/skills/impeccable/SKILL.md` as the main design workflow. Preserve the MG identity, Arabic/English support, evidence images, and existing review behavior.
- This project uses Streamlit. Apply the installed `developing-with-streamlit` skill for Streamlit changes; adapt design advice to the existing framework rather than replacing it.
- Use `emil-design-eng`, `mobile-native`, or `break-ui` under `C:/Users/Menna/.codex/skills/` for relevant interaction, mobile, and edge-case work.
- Use `C:/Users/Menna/.codex/skills/design-taste-frontend/SKILL.md` for an authorized new visual direction. Choose one primary design workflow per task and preserve the existing brand during routine refinements.
- Keep document matching, extraction, scoring, and review rules separate from visual changes. Verify review accuracy with appropriate existing checks; design skills do not establish accuracy.
- Shannon is for requested security testing on isolated local/staging environments with synthetic documents and disposable accounts. Run it as the unprivileged `mgtools` user inside WSL2's `Ubuntu-24.04` using `/opt/mg-toolkit/bin/shannon`; it requires Docker. Check readiness before a scan; installation is not a completed assessment.
- Do not activate Claude-Mem or the LinkedIn agent until the user requests them again. Do not copy customer documents or credentials into toolkit configuration.

## User interface preferences — confirmed 29 October 2026

- Tourism, Immigration and Job Seeker must remain separate tools at their existing separate URLs. Do not add a shared portal navigation bar or merge their screens unless the user explicitly asks. The MG Workspace remains a separate hub linking to each tool.
- Immigration live scores (Canada CRS and Australia GSM) must stay fixed and visible while scrolling the form. On smaller screens, reserve space below the header so scores do not cover form controls. Do not move them into normal document flow during future UI polishing.
