# 0009: Candidates sign in with a roll number; admins import them from CSV

Status: accepted (phase 2)

## Decision
- `identity.users.email` is now optional and `roll_number` was added (unique per tenant,
  `^[A-Z0-9][A-Z0-9/_.-]{0,31}$`, stored upper-case). Every user has at least one of them.
- Login takes `{tenant, login, password}`: a value with `@` is an email, anything else a roll
  number. Errors and rate limits are unchanged.
- `POST /users/import` takes up to 1,000 rows (`roll_number, full_name, email?`), all or
  nothing. Each candidate gets a generated password (three groups of four characters from an
  alphabet without look-alikes). The passwords are returned once, for a printable credential
  sheet and CSV download, and only their hashes are stored.

## Consequences
Institutions without candidate email addresses can run exams. Password resets for candidates
are an admin action until email arrives in phase 3.
