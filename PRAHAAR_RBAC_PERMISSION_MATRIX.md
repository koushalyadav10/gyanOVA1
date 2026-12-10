# PRAHAAR 4.0 — RBAC & Resource Permission Matrix

## 1. Roles
| Role | Description | Scope |
| :--- | :--- | :--- |
| `super_owner` | Sole platform owner | Unrestricted access to all students, content, Telegram, Vault, Backup, Audit Logs |
| `sub_admin` | Optional owner-delegated admin | Restricted to explicit boolean flags in `subadmin_permissions` (`can_view_students`, `can_create_students`, `can_edit_students`, `can_suspend_students`, `can_manage_content`, `can_view_reports`); cannot touch `super_owner` or Telegram/Vault |
| `student` | Enrolled learner | Access only to permitted Course/Batch/Subject/Chapter/Video/PDF/Quiz/CBT resources; isolated watch & test records |

## 2. Endpoint Access Matrix
| Endpoint Group | `super_owner` | `sub_admin` | `student` | Unauthenticated |
| :--- | :---: | :---: | :---: | :---: |
| `GET /login`, `POST /api/auth/login` | Allow | Allow | Allow | Allow |
| `GET /`, `/api/items`, `/api/stream/*`, `/api/pdf/*`, `/api/quiz/*` | Allow | Allow | RBAC-Filtered | `302 /login` / `401` |
| `POST /api/watch/*`, `POST /api/cbt/attempts` | Allow | Allow | Own `user_id` only | `401` |
| `GET /owner`, `/owner/student/{id}`, `/api/owner/*` | Allow | Per `subadmin_permissions` | `403 Forbidden` | `302 /login` / `401` |
| `GET/POST /api/backup/*`, `/api/scan/*`, `/api/sync/*` | Allow | Allow | `403 Forbidden` | `401` |
| `GET/POST /api/auth/*otp*`, `/api/auth/submit_2fa`, `/api/vault/*` | Allow | `403 Forbidden` | `403 Forbidden` | `401` |

## 3. Content Permission Precedence (`core/rbac.py`)
1. `super_owner` → Always `Allow`.
2. **Individual Student Override** (`scope_type='user', scope_id=user.id`): checked in order `item` → `chapter` (`Subject::Chapter`) → `subject` → `course`. Explicit `deny` or `allow` wins immediately.
3. **Batch Permission** (`scope_type='batch', scope_id=user.batch_id`): checked in order `item` → `chapter` → `subject` → `course`. If a batch defines any `allow` rules, unlisted resources are denied by default.
4. **Platform-Wide Visibility** (`scope_type='platform', scope_id='all'`): any `deny` rule hides the resource across the platform unless overridden at batch/student level.
