---
name: form_filling
description: Identify form fields on any website, enter user information, and request approval before submission.
triggers: fill, form, register, registration, signup, sign up, login, apply, application, submit, profile, enter details
mode: tools
---

# Form Filling Skill

Backend: if `chrome_*` tools are available, use `chrome_get_active_tab`,
`chrome_type`, `chrome_click`, and `chrome_read_page` on the user's real Chrome.
Otherwise use the Playwright tools below.

1. **Navigate & Inspect First**:
   - Open the target website (`open_website`) and call `inspect_form_fields()` to list all visible inputs, textareas, selects, checkboxes, and submit buttons.
2. **Enter Information Carefully**:
   - Use `type_text(selector, text, press_enter=False)` to fill each field one by one without prematurely submitting.
   - If any required field (e.g. name, email, password, phone) is missing from the user's request, ask the user for it instead of inventing fake personal data.
3. **Mandatory Approval Before Submission**:
   - **NEVER** click Submit, Register, Sign Up, Send, or Apply automatically.
   - After filling the available fields, summarize what was entered and **explicitly ask the user for approval** before submitting.
