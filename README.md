# Trinity Open On Demand

This project will fetch all the necessary information from Trinity tools and present it in the On Demand Dashboard as a separate application.

## Installation
This project requires `python3.10` and the python modules listed in the `requirements.txt` file in each submodule.
```
pip install -r requirements.txt
```

## Integration
In order to fully integrate this app inside OOD the following steps are required:
- Install `python3` and `python3-pip`
- Clone the repository to `/tmp/`
- Add required things to `/var/www/ood/apps/sys/`. Example ` cp -r /tmp/trinityx-ood/bmcsetup /var/www/ood/apps/sys/`
- Install the python modules located inside `requirements.txt` in each module.

## Which Luna account a Luna app uses
The Luna apps (node, group, osimage, osimagetag, network, rack, switch, otherdev, cluster, dns, secrets, bmcsetup, control and nodeboot) talk to Luna only, and pick the account as the luna command line does:

1. The signed-in person's own Luna login, `~/.luna/luna.ini`, as `luna access login` writes it, with its token in `~/.luna/token`. That login holds no password: a token Luna no longer takes is renewed at Luna, for as long after the login as Luna's `[API] RENEW` allows.
2. Otherwise the OnDemand account in `/trinity/local/ondemand/3.1/config/luna.ini`, when the person can read it. Its token is held in the app's memory only and is never written to a file.
3. With neither readable, the app shows a login form and logs in as `luna access login` does: it writes `~/.luna/luna.ini` and `~/.luna/token` and does not store the password. Luna's address comes from the OnDemand or the luna command line's `luna.ini`; when neither is readable the form asks for it, and an empty field means `localhost:7050`. When Luna refuses, the files that were there stay as they were.

One file is chosen. When Luna refuses its account, the app shows Luna's message and does not try the next one. A Luna that does not answer a login or a renewal is not a refusal: the app answers 502. A call Luna answers with 401 is signed in again once and resent. Each page names the account it uses, and so does the app's log.

The code is `credentials.py`, the same file in every Luna app; the paths it uses are in each app's `constant.py`. The tests in `tests/` fail when the copies of `credentials.py` differ.

## Which trixd account a trixd app uses
The users, slurm and alertx apps talk to trixd. Luna data reaches them through trixd's forward, `/api/v1/luna/...`, never from Luna itself. The alertx app alone has a fallback: when nothing accepts a connection at trixd's address, because trixd is not installed or does not run, it calls Luna itself for that request, reads and saves alike, as it did before trixd, with the Luna apps' account and login described above. Who is signed in plays no part in that: with trixd reachable, a person without a trixd account gets the password prompt of step 4, not Luna. The apps pick the trixd account in this order:

1. The person's own trixd login, `~/.trixd/trixd.ini`, with its token in `~/.trixd/token`. It holds the address and the name, never the password. trixd does not renew a token yet: when the token is missing, has expired or is refused, the app asks the peercred socket for a token of the same account, and when the socket refuses or signs in another account the person logs in again at the password prompt. The OnDemand account is not used for a person who has their own login.
2. Otherwise the signed-in person, through trixd's peercred socket, when it listens on the controller. trixd reads who connects from the connection, so no password is sent and no ini is needed. Its token is cached in `~/.trixd/token`. An account the socket refuses goes on to the next step.
3. Otherwise the OnDemand account in `/trinity/local/ondemand/3.1/config/trixd.ini`, when the person can read it. Its token is cached in `~/.trixd/token` too.
4. With none of these, the apps show a password prompt and sign in at `/api/v1/auth/token`. They write `~/.trixd/trixd.ini` and `~/.trixd/token` and do not store the password. When trixd refuses, the files that were there stay as they were. With no ini readable the prompt asks for trixd's address as host:port: left empty it is `localhost:7071` over http, and a typed one is asked over https.

A valid token in `~/.trixd/token` comes before every step, the peercred socket included: it is used, and nothing is asked, while it has not expired and was issued to the account this order picks; the names are compared without regard to case. There is one token file, as the luna command line keeps one; whichever step signs in, the peercred socket included, writes its token there and overwrites what was there.

trixd's address comes from `[API] ENDPOINT`, `PROTOCOL` and `VERIFY_CERTIFICATE` of the ini that is read: the person's own, else the OnDemand one. Only with no ini readable does the app use `localhost:7071` over http. The peercred socket is `/run/trixd/peercred.sock`. A sign-in that fails and a trixd that does not answer name the address and the socket that were tried, on the page and in the answer to the page's own calls.

An account the peercred socket refuses goes on to the next source: the OnDemand account, then the password prompt. A refusal from any other source ends there. A call trixd answers with 401 drops the cached token, starts the order again, signs in once and is resent, unless the 401 is Luna asking for the person's own Luna sign-in. A refused sign-in answers 401 with trixd's message, never 500. A trixd that does not answer, or answers 503 because it cannot sign anybody in at that moment, is not a refusal: the app answers 503, and the page offers to try again where trixd itself answered 503. Once signed in, an error trixd answers a call with, as when the person's role does not allow it, reaches the browser with trixd's status and message. Each page names the account it uses.

The slurm app changes the cluster's Slurm configuration, so it asks trixd which role the signed-in person holds (`GET /api/v1/auth/whoami`) and is shown only to a `manager` or the OnDemand account; anybody else gets 403 with the role they hold.

The code is `trixd_client.py`, the same file in each of the three apps; the paths it uses are in each app's `constant.py`. The tests in `tests/` fail when the copies differ.

## Users and groups
The users app manages the cluster directory, trixd's roles and Luna's usergroups through trixd, as the account above, so trixd and Luna decide what the person may do: the app compares no role itself. A tab whose list is refused is hidden; when every list is refused the page shows the first refusal's reason.

- The list shows the role trixd applies: the higher of the user's own role and the role their groups give. Where the two differ, it shows the user's own role beside it. Roles are given on the Roles tab, not in the user form. From a trixd that does not say which role it applies, the list shows the user's own role and marks it as such.
- A password is shown as `configured` or `unset`, never as its hash.
- A new user goes into the directory only; nothing is made in Luna until the user is given a role. Creating a name that is taken is refused, and an update never creates a name that is gone.
- The Roles tab gives a role to a user or to a directory group. A user's role is written to Luna, as a membership of the usergroup picked, and to trixd, which gets the highest role the user holds; each is tried whatever the other answered, and the message says where the role was written and why not elsewhere. The name is looked up in the directory first, and a name trixd does not have, or will not look up, gets no role. Where Luna does not show every usergroup, the trixd role is raised or kept, never lowered, and the message says so. A role trixd does not have is written to Luna only. A directory group's role is an entry in Luna's usergroup map, which its people get at their next Luna sign-in; trixd gives roles to persons only.
- A directory person who is no Luna user yet is made one with the source Luna resolves the signed-in person through. Signed in to Luna as a local user or as Luna's configuration account, that is refused with the reason, as is a new entry for a directory group.
- The Luna administrator box on a user's role form sets the Luna user's rights over all of Luna. It is written to Luna only, and only when the box was changed.
- A name that would read as another path in a daemon's address (it holds `/`, `?`, `#` or `%`, or is `.` or `..`) is refused before anything is asked.
- A deleted directory group takes its entry in Luna's usergroup map with it; when Luna does not allow that, the message says so.
- A deleted user leaves the directory first, then trixd's roles, then Luna, because Luna finds a user by name and a later user of the same name would take over what this one held. The delete succeeds when Luna keeps its user, and the message says that the Luna user is still there and why: the person deleting is not a Luna admin, Luna could not be asked, or the Luna user is a local one, which is never removed here.
- When a later step fails, the message says which steps were done.
- The Luna usergroups tab sets each usergroup's comment and hardware flag and shows its members; members and their roles are given on the Roles tab. Who may use which node or group is not set here.
- Someone Luna does not show every usergroup to is shown the usergroups of their own whose members Luna lets them read.
- An edit of a usergroup that is gone is refused; it is not created again.
- `users/tests/test_live.py` runs the Luna code against a real trixd and Luna instead of the tests' stand-in. It is skipped unless asked for: on a controller, as a trixd manager who is a Luna admin, run `python -m pytest tests/test_live.py --live` in the `users` folder. It changes only a usergroup, a user and a directory group it makes itself, and removes them. The directory keeps the home folder of a deleted user, so the test has that folder made in the temporary folder.

## Alert rules
- AlertX owns its two rule files and their two groups, `trinityx` (generic) and `service_trinityx` (service): a save writes every rule into one of these two, so groups of another name are flattened into them and a group's `interval` and `limit` are dropped.
- A save that leaves no rule at all is asked about first, and one that is not a document with a list of groups is refused.
- Through trixd, a change of the global hardware settings relabels the hardware rule files in batches of 100 nodes. The page shows how far it is; a batch that fails is named with its first and last node and ends the relabelling, and saving the setting again relabels every node.

## Packaging
CI builds one pip package that holds every app's backend together with its built frontend:
1. `frontend-build` reads `frontends.txt`. For each app listed there it runs `npm ci` and `npm run build` in `<app>/frontend/`, and copies the build into `<app>/app/assets/`.
2. `build-job` makes the pip package from the backend and the built assets. The `frontend/` folders are not part of it.
3. On `development` and `main`, `publish-job` uploads the package as `trinityx-ood-3.1.<build time>.tar.gz` and points `trinityx-ood-3.1.latest.tar.gz` at it.

Version 3.1 needs trixd, so only TrinityX 16.2 and later install it. TrinityX 16 and 16.1 have no trixd and keep installing `trinityx-ood-3.0.latest.tar.gz`, the last 3.0 build, which stays in the same folders. The per-app `<package>-1.0.latest.tar.gz` files that TrinityX 16 downloads are no longer published (`frontend-publish` is switched off), so they stay at their last build too.

`<app>/app/assets/` holds the committed build of each frontend. CI rebuilds it from `<app>/frontend/` on every pipeline, so the package always carries a fresh build. To keep the committed copy current, run `npm run build` in `<app>/frontend/` after a frontend change and copy `dist/` into `<app>/app/assets/`. A new frontend must be added to `frontends.txt`, or the pipeline fails.

## Development mode
Every app with a `frontend/` folder can run against its live frontend, so backend and frontend changes reload without a build.

You need a TrinityX controller with the OOD apps installed, because the app reads the controller's Luna configuration (`/trinity/local/ondemand/3.1/config/luna.ini`), plus Node.js 20.19 or later and npm on that controller.

1. In the app's `constant.py`, set `APP_STATE = False`. Do not commit it: the pipeline rejects `APP_STATE = False`.
2. On the controller, as root, from the app's folder in your checkout of this repository:
   ```
   /trinity/local/python/bin/python3 app.py
   ```
3. Open `http://<controller-ip>:7755/` (nodeboot: port 7756).

`devserver.py` starts the app's Vite dev server on port 5173 and runs Flask in debug mode. The page Flask renders loads the frontend from Vite instead of `app/assets/index.js`. `Ctrl+C` stops both.

- The first start runs `npm ci`, and again whenever `package-lock.json` changes.
- The browser must reach ports 7755 and 5173 on the controller. With firewalld: `firewall-cmd --permanent --add-port=7755/tcp --add-port=5173/tcp && firewall-cmd --reload`.
- Run one app at a time: Vite always uses port 5173.
- Flask's own messages, such as reloads and the debugger PIN, go to `/var/log/luna/luna2-web.log`.
