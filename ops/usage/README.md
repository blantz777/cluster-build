# Daily usage report

`usage.py` mails, once a day, what a public app was used for the day before: visitors, quizzes
started and finished, what was chosen (language, version, level, length), the busiest hour,
refusals and errors, how much of the day it was up, and the last seven days side by side. Code
Quiz is the first app in it (`APPS` in the script; another app is one more entry).

```bash
ops/usage/usage.py --print                   # yesterday, printed: no mail, nothing kept
ops/usage/usage.py --print --day 2027-01-01  # another day
ops/usage/usage.py                           # yesterday, mailed and kept
ops/usage/install.sh                         # the login agent on defiant: every day at 07:15
```

Where the numbers come from:

- **The web server's access log**, the app's lines only, read over `ssh webserver` with `sudo`
  (the log is root's). A visitor is an address that loaded the page. Addresses are turned into a
  mark, counted and forgotten: none is written to disk or put in the mail.
- **Prometheus**, for the share of the day the app answered its health probe.
- Requests from the home network are counted apart: private addresses, and the site's own public
  address (the site is served from the home, so a request from inside the house to its name
  arrives from that address).

Each day's counts are appended to `~/ai-env/usage/<app>.jsonl` (the newest 400 days), so the
week's table does not depend on how long the web server keeps its logs. Mail goes through the
router's mailer settings (`~/ai-env/router/smtp.properties`), as the monitoring watchdog's does.

## Where visitors came from

Since 2027-01-01 the site's access log is in the `combined` format (`CustomLog logs/ssl_access_log
combined` in `ssl.conf`, in place of `TransferLog`), which carries the referring page and the
browser. From those the report adds "Came from" (the sites that linked a visitor to the page),
how many visitors were on a phone, and how many crawlers were left out of the counts. Lines from
before the change have neither; for a day made only of those the report says that it cannot tell.
