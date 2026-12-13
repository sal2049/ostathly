# Adding a university

Universities are **data** in `src/ostathly/universities.yaml`. One Blackboard adapter serves all of them.

## 1. Discover
```bash
ostathly discover https://lms.example.edu.sa
```
This prints:
- the Learn version (public endpoint)
- the login methods it found: Blackboard form, CAS links, SAML buttons with labels, Nafath mentions, the built-in MFA widget
- the student SSO button, picked by labels like "دخول الطلاب" or "Student"
- a draft registry entry

## 2. Add the entry
Copy the draft into `universities.yaml`:
```yaml
- id: example
  short: EX
  name_en: Example University
  name_ar: جامعة المثال
  type: public
  base_url: https://lms.example.edu.sa      # canonical host (cookies are stored only for this)
  aliases: [https://example.blackboard.com]  # other hostnames that serve the same site
  learn_mode: ultra
  login:
    methods: [saml_portal, nafath]
    idp_hosts: [sso.example.edu.sa]
    start_url: /
    student_sso_url: /auth-saml/saml/login?apId=_175_1&redirectUrl=...
  notes: ...
  verified: false
```

## 3. Verify with a real student there
A student at that university runs:
1. `ostathly login example`
2. `ostathly probe example`, then sends you the report

Check the report for:
- `me_public.ok` is true (cookie session accepted by REST)
- `content_handler_ids` and `gradebook_category_titles`, to confirm assignments vs. tests
- whether `my_attempts` works (needed for submit)

Then set `verified: true`. Submit becomes available there.

## Keep the registry honest
`python scripts/check_registry.py` checks every entry against its live site (Learn API and login page). Run it before each release.

## Any URL works without a registry entry
`ostathly login https://x.blackboard.com` creates an ad-hoc, unverified entry. Submit stays off for it.

## Not supported
Universities on Moodle are out of scope. The adapter interface leaves room for a Moodle adapter later.
- PSU (`lms.psu.edu.sa`)
- Alfaisal
- YU
- DAU
- UM
- FBSU
