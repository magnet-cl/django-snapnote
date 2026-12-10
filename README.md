# django-snapnote

Let your users report a problem from any page: a floating button captures the tab, lets them
crop it, draw on it and creates a ticket you can review in the admin or in built-in views.

Requires only Django (4.2–5.2) and Pillow. No DRF, no Node, no build step for you. The widget is a
self-contained bundle rendered in a Shadow DOM, so your CSS and ours don't interfere.

## Install

```bash
pip install django-snapnote
```

```python
# settings.py
INSTALLED_APPS += ["snapnote"]          # needs django.contrib.auth and staticfiles

# urls.py
path("snapnote/", include("snapnote.urls")),   # report endpoint + management views
```

```django
{# in your base template (the view needs the request context processor) #}
{% load snapnote_tags %}
{% snapnote_button %}
```

Then `python manage.py migrate`. Uploaded images use your `MEDIA_ROOT`/storage.

## Settings

| Setting | Default | Purpose |
| --- | --- | --- |
| `SNAPNOTE_CAN_REPORT` | `"snapnote.permissions.is_authenticated"` | Dotted path to `user -> bool`: who sees the button and may report |
| `SNAPNOTE_REPORT_PERMISSION` | `None` | Optional Django permission (`"app_label.codename"`) users must also have to see the button and report. Combined with `CAN_REPORT` (both must pass) |
| `SNAPNOTE_NOTIFIERS` | `["snapnote.notifiers.email"]` | Callables `(ticket, absolute_url)` run after a ticket is created |
| `SNAPNOTE_NOTIFY_EMAILS` | `[]` | Recipients of the email notifier (nothing is sent if empty) |
| `SNAPNOTE_BASE_TEMPLATE` | `None` | Template the management views extend; it only needs `{% block content %}` |
| `SNAPNOTE_ENABLE_MANAGEMENT_VIEWS` | `True` | List/detail views (the admin is always registered). Also switches off "My tickets" |
| `SNAPNOTE_SEARCH_UNACCENT` | `False` | Accent-insensitive search (PostgreSQL + `django.contrib.postgres` only) |
| `SNAPNOTE_MAX_UPLOAD_MB` | `5` | Per-image size limit |
| `SNAPNOTE_MAX_DIMENSION` | `8000` | Max width/height in pixels |
| `SNAPNOTE_UPLOAD_TO` | `"snapnote/"` | Prefix in the storage |
| `SNAPNOTE_THROTTLE` | `"10/hour"` | Reports per user (`second`, `minute`, `hour`, `day`); uses Django's cache. `None` disables |
| `SNAPNOTE_JIRA_READ_EMAIL`, `SNAPNOTE_JIRA_READ_API_TOKEN` | `""` | Optional read-only credentials for `snapnote_jira_export` (default: the `SNAPNOTE_JIRA_*` ones) |
| `SNAPNOTE_SLACK_WEBHOOK_URL`, `SNAPNOTE_SLACK_TIMEOUT` | `""`, `10` | Incoming webhook (required) and HTTP timeout of the Slack notifier |
| `SNAPNOTE_BASE_URL` | `""` | Public site URL used to link tickets from Jira issues created by `snapnote_retry_jira` |
| `SNAPNOTE_AUTO_INJECT` | `False` | Also add `snapnote.middleware.AutoInjectMiddleware` to `MIDDLEWARE` to insert the button automatically. Incompatible with strict CSP and streaming responses |

**My tickets.** Users who pass `SNAPNOTE_CAN_REPORT` but have no Django permissions get the same list, detail and
**Close** views limited to the tickets they reported (other people's tickets return 404). They do not see Jira
data or who closed a ticket, and cannot reopen, delete or retry Jira; those need the model permissions. Link them to
`{% url 'snapnote:ticket_list' %}` from your own menu.

Customise the look by overriding CSS variables on `#snapnote-root`
(`--snapnote-accent`, `--snapnote-accent-text`, `--snapnote-z-index`, `--snapnote-font`).

## Permissions

Reporting follows `SNAPNOTE_CAN_REPORT` and, if set, `SNAPNOTE_REPORT_PERMISSION = "myapp.can_report_problem"`
(any permission of your project, also via groups; superusers always have it). The button is hidden and the
endpoint returns 403 for users without it. `manage.py check` warns (`snapnote.W004`) if the value is malformed. Managing uses the model permissions
`snapnote.view_ticket`, `change_ticket` and `delete_ticket` (superusers have them all).
Anonymous users are redirected to `LOGIN_URL`; authenticated users without permission get 403.

## Notifiers

The signal `snapnote.signals.ticket_created(sender, ticket, request_url)` is sent after commit.
A notifier is any callable; a failing one is logged and never breaks the report:

```python
# myproject/notifiers.py — custom notifier recipe (Slack is built in, see below)
import requests
def slack(ticket, url):
    requests.post(settings.SLACK_WEBHOOK, json={"text": f"New ticket: {ticket.title} {url}"}, timeout=5)

SNAPNOTE_NOTIFIERS = ["snapnote.notifiers.email", "myproject.notifiers.slack"]
```

### Slack notifier

Built in, opt-in and dependency-free (stdlib only). It posts a short summary (title, description, page URL,
reporter and a link to the ticket) to a Slack [incoming webhook](https://api.slack.com/messaging/webhooks).
Images are never sent. Ticket text is untrusted: it is escaped for Slack mrkdwn (so `<!channel>` or links
typed by a user are shown as plain text).

```python
SNAPNOTE_NOTIFIERS = ["snapnote.notifiers.email", "snapnote.notifiers.slack"]
SNAPNOTE_SLACK_WEBHOOK_URL = os.environ["SLACK_WEBHOOK_URL"]
```

`manage.py check` warns (`snapnote.W003`) if the webhook URL is missing. A failure is logged without the
webhook URL and never breaks the report. Notifiers run synchronously after commit.

### Jira notifier

Built in, opt-in and dependency-free (stdlib only). It creates a Jira Cloud issue per ticket, with the
page URL, a link to the Snapnote ticket and, optionally, the screenshot and annotations attached:

```python
SNAPNOTE_NOTIFIERS = ["snapnote.notifiers.email", "snapnote.notifiers.jira_issue"]
SNAPNOTE_JIRA_URL = "https://yourcompany.atlassian.net"
SNAPNOTE_JIRA_EMAIL = "bot@yourcompany.com"
SNAPNOTE_JIRA_API_TOKEN = os.environ["JIRA_API_TOKEN"]   # https://id.atlassian.com/manage-profile/security/api-tokens
SNAPNOTE_JIRA_PROJECT = "APP"                            # project key
# optional: SNAPNOTE_JIRA_ISSUE_TYPE = "Bug", SNAPNOTE_JIRA_LABELS = ["snapnote"],
#           SNAPNOTE_JIRA_ATTACH_IMAGES = True, SNAPNOTE_JIRA_TIMEOUT = 10
```

The issue key is saved in `Ticket.jira_key` as soon as Jira creates the issue (even if an attachment
fails later), shown with a link in the views and admin, and exported by `snapnote_export`.
Tickets created before enabling the notifier have no key.

If Jira fails, the ticket is still created and the error is stored (without credentials, max 300
characters) in `Ticket.jira_error`: the list and detail views show a "Jira failed" badge with the
error, the admin has a Jira filter, and users with `change_ticket` get a **Retry Jira** button in the
detail view. To retry in bulk (for example after a Jira outage):

```bash
python manage.py snapnote_retry_jira [--dry-run]
```

Tickets created before Jira was configured have no error to retry: the detail view shows **Create Jira issue**
for them, and `snapnote_retry_jira --include-untried` creates issues for the open ones (add `--all` to include
closed tickets).

Set `SNAPNOTE_BASE_URL = "https://your-site.example.com"` so those issues link back to the ticket.
A retry never creates a second issue for a ticket that already has a key. If the issue is created but
an attachment fails, the key is kept and the error is shown next to it. Failures that happened before
this was recorded (versions up to 0.4.0) cannot be retried automatically.

`manage.py check` warns (`snapnote.W002`) if a required setting is missing. Use a dedicated
Jira account with access only to that project. Notifiers run synchronously after commit with the
timeout above; for heavy use, wrap it in your own task queue. Screenshots may contain sensitive
data: they are attached to the issue, so keep `SNAPNOTE_JIRA_ATTACH_IMAGES = False` if the Jira
project is broader than who may see them.

## Export tickets for an AI coding assistant

```bash
python manage.py snapnote_export 42            # one or more IDs
python manage.py snapnote_export --open        # every open ticket
python manage.py snapnote_export 42 --output /tmp/tickets
```

Writes `snapnote-export/ticket-42/` with `ticket.md`, `ticket.json`, `screenshot.png`,
`annotations.png` and `screenshot_annotated.png` (the screenshot with the user's marks drawn on
it), so a tool like Claude Code can open the folder and see the problem without database access.
It reads from the database of the environment where it runs: to export production tickets, run it
there (or on a restored dump) and copy the folder.

The text of a ticket is written by an end user, so `ticket.md` labels it as untrusted data and
places it in code fences; still review any change an assistant proposes before merging it, and
do not export into a repository you will commit (screenshots can contain sensitive data).

## Export a Jira issue (no database needed)

```bash
python manage.py snapnote_jira_export APP-7          # one or more keys
python manage.py snapnote_jira_export APP-7 --comments
```

Reads the issue from Jira (read only) and writes `snapnote-export/jira-APP-7/` with `ticket.md`,
`ticket.json`, the image attachments and, when the Jira notifier attached them,
`screenshot_annotated.png`. It reuses your `SNAPNOTE_JIRA_*` settings, so the credentials stay in
your Django settings and an AI assistant that runs the command never needs to be given them.
Optionally set `SNAPNOTE_JIRA_READ_EMAIL` / `SNAPNOTE_JIRA_READ_API_TOKEN` to use a read-only account.

Only keys of `SNAPNOTE_JIRA_PROJECT` are accepted, non-image attachments are skipped and comments are
left out unless you pass `--comments` (anyone with access to the project can write them, so they are
untrusted text). Everything is labelled as untrusted data in `ticket.md`. The credentials still exist
on the machine where the command runs; use a read-only account and keep them out of the repository.

## `/ticket` command for Claude Code

```bash
python manage.py snapnote_install_claude_command
```

Copies a `/ticket` command into `.claude/commands/ticket.md` of your project (and adds
`.snapnote-tickets/` to `.gitignore`). Then, in Claude Code: `/ticket 42`. Claude exports the ticket (`/ticket APP-7` takes a Jira key and uses `snapnote_jira_export`),
reads the text and the annotated screenshot, locates the code behind the page, writes a test,
fixes the problem, runs your tests and opens a pull request, and stops there: it never merges,
deploys or closes the ticket.

The installed file is yours to edit. Its **Project settings** section sets the export command,
test and lint commands, base branch and branch name. If tickets live in production, point the export
command at a remote one (the file has an `ssh` example) so the folder lands in your checkout.
Re-running the installer does not overwrite your edits unless you pass `--force`; do that after
upgrading the package to get a newer template, and re-apply your settings.

Ticket text is user-written, untrusted input: the command tells Claude to treat it only as a
problem description. Always review the PR.

## Security and deployment notes

- **Screenshots can contain sensitive data.** Serve `MEDIA_ROOT` only to authenticated staff (or use a
  private storage); do not expose it publicly. Purge old reports with
  `python manage.py snapnote_purge --older-than 90` (`--dry-run` to preview).
- **Permissions-Policy**: the browser needs `display-capture=(self)`. With `display-capture=()`
  (also sent by some proxies) capture never works and users get the upload fallback.
- **CSP**: allow `img-src blob: data:` and `style-src 'unsafe-inline'` (the Shadow DOM stylesheet
  is inline) and `script-src` for the static bundle.
- Uploads are validated (PNG/JPEG/WebP only, no SVG), size/dimension limited and re-encoded with Pillow.
- `page_url` must be http(s) and is never rendered as a clickable link otherwise.
- The report endpoint uses Django's CSRF protection. The widget is compatible with
  `CSRF_COOKIE_HTTPONLY = True` and `CSRF_USE_SESSIONS = True`: the token is embedded in the page
  (like `{% csrf_token %}` in a form), not read from the cookie. If you cache whole pages, a cached
  token can go stale; exclude pages with the button from the cache or use per-user caching.
- Behind a proxy, set `CSRF_TRUSTED_ORIGINS` and `SECURE_PROXY_SSL_HEADER` as Django requires.
- Capture uses `getDisplayMedia` (desktop browsers). On mobile the user attaches an image.

## Development

```bash
pip install -e . pytest pytest-django
pytest                      # SQLite; SNAPNOTE_TEST_DB=postgres for PostgreSQL
cd frontend && npm ci && npm run build   # writes src/snapnote/static/snapnote/snapnote.js
npm test && npm run e2e
```

The built `snapnote.js` is committed/packaged so installing the wheel never needs Node.
