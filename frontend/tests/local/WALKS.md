# The local walk-throughs, and when each last ran green

⚠️ **THIS FILE EXISTS BECAUSE A WALK WENT RED FOR FIVE DAYS AND NOBODY KNEW.**
`5dd34500` ("PR C: the shell Susan gets — no sidebar") changed the shell an
area-limited user gets. `payroll-week44-walkthrough.spec.ts` asserted the
sidebar, died on its third assertion, and **checked nothing past that point
from 2026-11-18 to 2026-11-23** — the main walk for Susan's weekly payroll,
reporting a shell change as a payroll failure.

Nothing connected the two. The shell change was correct, the walk was correct
when written, and no instrument in the repo related them.

⚠️ **AND IT WAS REPORTED ONCE AS "PRE-EXISTING" BEFORE BEING FIXED.** "Fails
identically with and without my change" is true, and it answers *did I break
this* rather than *is this working*. CLAUDE.md §11's standing question — WHEN
DID THIS LAST PASS? — is owed to a walk the moment it goes red; here the answer
was a date and a commit, not noise.

## What the guard does, and what it deliberately does NOT do

These walks need two local servers, a seeded database and a real payroll export
that is not in the repository. **CI cannot run them, and pretending otherwise
would be the worse answer** — a job that cannot run is a channel that cannot
report.

So the guard is not "run the walks". It is: **nothing a walk depends on may
change without the walk being re-run.** Each entry below stamps a
**content hash of every file the walk depends on**, taken when it was last seen
green. `walk-freshness.test.ts` recomputes them and fails when any has moved,
NAMING the path.

On `5dd34500` that check goes red, because `limited-shell.tsx` is in the 5a
walk's dependency set — it would have fired on the PR that caused the problem.

⚠️ **HASHES, NOT COMMIT SHAs, AND THE FIRST VERSION USED SHAs AND CI CAUGHT
IT.** `git merge-base --is-ancestor` reads better and fails twice off a
laptop: `actions/checkout@v4` is shallow, so the stamped commits are not in the
clone (CI said so, correctly, by refusing rather than passing); and **this repo
squash-merges**, so a SHA stamped on a branch is unreachable from `main`
afterwards and the guard would have gone permanently red one commit after
landing. A hash over the bytes answers the same question and never asks about
history. `verified_at_commit` is kept as provenance for a human and is not an
input to the check.

⚠️ **NO TIME COMPONENT, DELIBERATELY.** A "re-run every N days" rule would go
red whenever nobody happened to run them, which is most weeks — and a check
that is usually red is the dark channel this file is about. The trigger is a
CHANGE, not a calendar.

## How to re-stamp

Run the walk, confirm it green, then:

    npm run walks:stamp            # prints the block
    node scripts/stamp-walks.mjs --write   # or rewrites WALKS.md in place

⚠️ **STAMP ONLY AFTER THE WALKS HAVE ACTUALLY RUN GREEN.** The script reads
bytes off disk and cannot know whether anybody ran anything, so this is the one
step a person has to mean. A stamp taken from a tree nobody walked is a green
check over an unverified surface — the exact condition the guard exists to
detect. The commit is read from `git rev-parse HEAD`, never typed.

    cd backend && python scripts/seed_week44_walkthrough.py     # prints week_id
    cd ../frontend
    PW_WEEK_ID=<the id it printed> PW_BASE_URL=http://localhost:5199 \
      PW_HOURS_PDF=~/Downloads/Payentry_Employee_Hours_2026-10-25_to_10-31.pdf \
      SECRET_KEY=... DATABASE_URL=postgresql://localhost:5432/note5a_clean \
      npx playwright test -c playwright.local.config.ts <walk>

⚠️ `PW_BASE_URL` is needed because vite binds IPv6 `localhost` while the config
defaults to `127.0.0.1`, which refuses the connection. `SECRET_KEY` and
`DATABASE_URL` are needed by the walks that shell out to the database — without
them those walks fail with a raw "Command failed", which reads as a product
failure and is a missing variable.

⚠️ The 5a walk ANSWERS a finding, so it is not repeatable without re-running
the seed. It says so when the finding is already answered.

## The walks

<!-- walks:begin -->
```json
[
  {
    "walk": "dark-mode-probe.spec.ts",
    "what": "What actually puts the SIGNED-IN app into dark mode, at both OS colour-scheme settings. Signed in, because the tenant theme re-declares the tokens at runtime and a pre-auth check reads the wrong document.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "src/lib/theme-mode.ts": "bdd7ada46f4c6b50b0ed1e7f6ea3a9dce22cc77bdd1cb213447cf525a1a4021b",
      "src/styles": "07509078b4ad73628ded544cf4a803ac037cd0f1a8ae5ea67c4bc4a995a537a3",
      "tests/local/dark-mode-probe.spec.ts": "b7a26d8d685b8ae1c1d20bd82b01d3e568adbf31bdb722a1dcdc0035d417aa5d"
    }
  },
  {
    "walk": "employee-status-walkthrough.spec.ts",
    "what": "Recording an employee's payroll status, and the union form's line 1 coming off its check-counting fallback.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/app/services/payroll/employee_status.py": "e0b55bfa11d25a01f835a6c22a1d90ee2a24c79e462d15c0c833736df596d795",
      "../backend/app/services/payroll/r115_form.py": "09ea1c5300081c039044490313cdf4826446d51f4fd538a7129ef29cba377625",
      "../backend/app/services/payroll/week_focus.py": "c23ff52bff22083e62afb493a8c2d2e8119cf0f07695cd7fb9225b8d533cae78",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/components/payroll/PeopleList.tsx": "b7ab163e66cc7acc67e8501776fc47530633df0980bd6c62e850fa76b9ae1944",
      "src/components/payroll/PersonPane.tsx": "58dd70742a72540c65e98ffd53beb5f7e93179e82fcf6b8786b3cd1fcdd02d1d",
      "src/components/payroll/UnionFormCore.tsx": "aba457fccc5497c6e1d8d24a44119a593736eb91c80ad8caedf8550aa0337b53",
      "src/components/payroll/panes/EmployeeStatusRow.tsx": "b46eceb5f4abe7c4f725ec7a928711d5df5b3a8ba5dd606293bada9d1ab0f908",
      "src/components/payroll/panes/PayrollPaneStack.tsx": "d4d31133681d201c82d43f3deca9204935257669b29320d2b7294706ec368aba",
      "src/components/payroll/panes/panes.tsx": "32f5ff8c071c26804ce7ea2ec34868e92cb95d73600846d0c938345046f2a12e",
      "src/lib/payroll/figures.ts": "6fe74665f53638eb047fc1291d7774f0d6c23a40ce2ba265eba3ad60ecebb06d",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "src/pages/payroll/payroll-people.tsx": "f77339bcf72eb902d1c1264fab9cac35958e43e4c70f66e412ec5cd963229bb8",
      "tests/local/employee-status-walkthrough.spec.ts": "ef3ee8d7377612455ed93141cb0f53036c257b1e3fd1ad177eb769905bca01c6"
    }
  },
  {
    "walk": "focus-contrast.spec.ts",
    "what": "Contrast on every registered Focus, ASSERTED against WCAG AA (4.5:1 body, 3:1 large) from the rendered pixels, with a degenerate capture REFUSED rather than scored. Thirteen Focus types x light/dark, both schemes booted. Dark mode is strict for every core; the eleven-core expected-fail list applies to LIGHT only and may only shrink. funeral-scheduling opens against the hopkins-fh demo tenant.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/scripts/seed_fh_demo.py": "9742c72d7edacb725a992583515a0b36282342a93563f07c69f36141bf48dd00",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/components/focus": "71427e9f64774c2163105596e7f0f5e646add99c08094d59068f1035b216771c",
      "src/contexts/focus-registry.ts": "5b2dc08f89ea0320c18d278ddd24d6438662d584b9d8f81c0f22b54c2094314c",
      "src/styles": "07509078b4ad73628ded544cf4a803ac037cd0f1a8ae5ea67c4bc4a995a537a3",
      "tests/local/focus-contrast.spec.ts": "699c1db59eeb6e6135f3c670d87b84768277d31d72a52d8dd7480b361485189c"
    }
  },
  {
    "walk": "grey-contrast.spec.ts",
    "what": "The three greys on all four surfaces in both modes, measured on LIVE elements inside the signed-in app rather than from the token files.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "src/lib/visual-editor/themes/base-tokens.ts": "81f2b15a681877c5cd86599f6dd8886f529f5e138c465cbf9e29416c4c7eeb1c",
      "src/styles": "07509078b4ad73628ded544cf4a803ac037cd0f1a8ae5ea67c4bc4a995a537a3",
      "tests/local/grey-contrast.spec.ts": "88ab089dc9e402b5fad1d5d9302e54c5e0ad66af1051c14c2f73a8df3fc647fb"
    }
  },
  {
    "walk": "hours-answer-round-trip-walkthrough.spec.ts",
    "what": "Two users, one question: Susan asks from the weekly Focus, Tom answers in his own browser context at phone width, and his answer comes back as a one-press decision she accepts. Then the unanswered path — the Wednesday 09:00 return, driven by an injected clock taken from what the seed printed, never by waiting for Wednesday.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/app/services/payroll/computed_correction.py": "37246ed0bea838c1bc72acc1ec7517c2bb9df07371f6b8a08c2d7ad7a0d5508f",
      "../backend/app/services/payroll/hours_answer.py": "77dafb05df844f389cf353df63173c12cb8326b11b37279151a4a0c075b4f8f7",
      "../backend/app/services/payroll/hours_questions.py": "403efed23db8a6e762059d217a846013cf37154085160aecaa4ff7f1adf8e7cb",
      "../backend/app/services/payroll/week_focus.py": "c23ff52bff22083e62afb493a8c2d2e8119cf0f07695cd7fb9225b8d533cae78",
      "../backend/scripts/seed_hours_question_walkthrough.py": "e391a9672e3c79f8f330a3ab8e4d3698c22d141c65b5572846a19b5525e8f047",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/components/payroll/WeeklyPayrollCore.tsx": "64f0bca277832a2b26cc99ba30cc26052a6eb9a86463c5438c4f395ff66ee474",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "src/pages/note/NotePage.tsx": "29abf70c0d4bfbc5a14c083ef2c306231f78b829884ee59acdcc6062fc6bc8a8",
      "src/pages/payroll/hours-questions.tsx": "7c6177253b846e77f4bdf919dfbb4949501b17c94172aacdfd612463310bbcd9",
      "tests/local/hours-answer-round-trip-walkthrough.spec.ts": "59b41ff6cacdd9f41cf926cbd77e5a9e75efc095105ed97f2f8a87abb74a54c0"
    }
  },
  {
    "walk": "hours-question-phone-walkthrough.spec.ts",
    "what": "Tom answers one of Susan's hours questions on a phone (390x844): the question with Opas's reasons, the numbered answers, his tap targets, the hours-only timecard, and that answering shuts the week behind him. Also that he reaches nothing else of payroll.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/app/services/payroll/hours_answer.py": "77dafb05df844f389cf353df63173c12cb8326b11b37279151a4a0c075b4f8f7",
      "../backend/app/services/payroll/hours_questions.py": "403efed23db8a6e762059d217a846013cf37154085160aecaa4ff7f1adf8e7cb",
      "../backend/app/services/payroll/week_focus.py": "c23ff52bff22083e62afb493a8c2d2e8119cf0f07695cd7fb9225b8d533cae78",
      "../backend/scripts/seed_hours_question_walkthrough.py": "e391a9672e3c79f8f330a3ab8e4d3698c22d141c65b5572846a19b5525e8f047",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/App.tsx": "dd29cfe2924338a65c01ecb3dec77a8662e1bdbba7d7dcb0fc4703171fbd03fa",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "src/pages/payroll/hours-questions.tsx": "7c6177253b846e77f4bdf919dfbb4949501b17c94172aacdfd612463310bbcd9",
      "tests/local/hours-question-phone-walkthrough.spec.ts": "3112a886cc7da8364e7c193b0daa18a5a77513ee6c9db626cf8d502b1ce36b8b"
    }
  },
  {
    "walk": "opas-shell-walkthrough.spec.ts",
    "what": "The shell she gets and Opas as her only entrance: no sidebar, the sphere quiet, payroll-only capabilities, cmd-K.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/App.tsx": "dd29cfe2924338a65c01ecb3dec77a8662e1bdbba7d7dcb0fc4703171fbd03fa",
      "src/components/layout/limited-shell.tsx": "768c5ddc6adc319d9065adc2471c3d44d816c8c2563e47689a2206840d397074",
      "src/components/layout/tenant-shell.tsx": "91b2f54ed5e5bd9f60adcfed4403f0c699c54f169cd48c02f2675fd4a258b5e5",
      "src/components/opas": "7ea624a3a7db373d8dbfff5ace45b493d7c3393724c6e546c3aa703fe292f03b",
      "tests/local/opas-shell-walkthrough.spec.ts": "bfdac2318f4edb0ecbfc53e15badf56d1144d8eb60771d564e286116602f00c6"
    }
  },
  {
    "walk": "past-week-walkthrough.spec.ts",
    "what": "Getting back to a PAST payroll week, as the payroll-only user. Measured in production 2026-12-18: typing `payroll` opened the week being processed and nothing else, and `week 44` + Enter did nothing — week 44 had imported hours and open questions and was reachable by no control, no phrase and no URL she had. The Focus had one entrance and it moved every Saturday. Walks the switcher, the URL, Opas by week number and by a date inside the week, the date that lands one week LATER than the brief expected, and an approved week opening for reading while still printing.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "0e35422f8bf6ec3800ad5e826d8d3da4537caba7",
    "fingerprints": {
      "../backend/app/api/routes/opas.py": "96266c509eebb8f2c7f2741f4884fab0e2bb54844ec7d6f0adca422f53553f4b",
      "../backend/app/api/routes/payroll_reports.py": "f0ca487204b8897d52d268bc5aa5053a1cb0c023997a8d1954bf443e6cc74b95",
      "../backend/app/core/areas.py": "cee51875d43cfd82ba021bc58f4a5ce004b07b0cef6a1e6185198b76a4cfac3b",
      "../backend/app/services/opas/capabilities.py": "347a226d5009879b7afbb90fd7ae8a224c93c1ec8f06223daf0208c97765e8ed",
      "../backend/app/services/payroll/week_calendar.py": "c72b454df469c44323d623f535afcb6adc375c736a88259e0eec2dc00cd3a9ba",
      "../backend/app/services/payroll/week_index.py": "75441ece69f7b72f4238dc4c0eb364639f0a50c3b948037a4feac9ede36a33b9",
      "../backend/app/services/payroll/week_phrase.py": "e4e046da5041a3c2a4ec7e81b9fe6843a2eb1f551bb1dfca83ffc8bee62d1ba9",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/components/opas/OpasHost.tsx": "a6bf9d4fd6e069b2516b55eababc0e876ea8cc6ac54c44773b38174af13c1ba4",
      "src/components/payroll/WeekFilesStep.tsx": "f5a2221d079855f8438d53b3133847726a210795555505410c391387192ac9d6",
      "src/components/payroll/WeekSwitcher.tsx": "89db197b7a7f02054581e16da3a90f5b7a7f5b3ee069b914f20e577fdf38d49d",
      "src/components/payroll/WeeklyPayrollCore.tsx": "64f0bca277832a2b26cc99ba30cc26052a6eb9a86463c5438c4f395ff66ee474",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "src/services/opas-capabilities-service.ts": "0c5673929819e1628ec1893a443ee8a7bebeda04b50f95e1102852ec2817f947",
      "tests/local/past-week-walkthrough.spec.ts": "b90b693a290192cdd45afe2dde8f94cfdcb61a2c1116c8c2e59ca0159a9cb1dd"
    }
  },
  {
    "walk": "payroll-inbound-walkthrough.spec.ts",
    "what": "Payentry's email becomes a week: a Svix-signed webhook carrying week 44's REAL exports (never committed) -> card 5 says accepted and what it imported -> the week is on the payroll page -> the files are released and their fingerprints kept. 170 lines, 25 people, 708.61 hours - the same figure the upload path's golden asserts, which is the point.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "src/lib/payroll/setup-api.ts": "942d714c6ac26637c26f0656d3f193839017dae873fd3dccd6cedece1f7c90b1",
      "src/pages/payroll/payroll-setup.tsx": "31318abbede02488040c12bfc120a777c5daea03eee592ccf083c8bfc51ee625",
      "tests/local/payroll-inbound-walkthrough.spec.ts": "a58b3c40f77edac0c8c4061c3d29c17837b7012a3a777f885f35d0c3378eb703"
    }
  },
  {
    "walk": "payroll-week-states-walkthrough.spec.ts",
    "what": "The note's payroll line across the week's states: open (before Monday 09:00), overdue (after it, carrying the Wednesday cutoff too), arrived (naming email or upload and when), register (after Thursday's cheques). The state is arranged in the database by walk_payroll_week_states.py, not waited for — a walk that only ran 'today' would show whichever state the calendar supplied.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "src/pages/note/NotePage.tsx": "29abf70c0d4bfbc5a14c083ef2c306231f78b829884ee59acdcc6062fc6bc8a8",
      "tests/local/payroll-week-states-walkthrough.spec.ts": "e7b960fe13d72f0804b71efe29f7efc7b795dfb1a7a6fcdd682b412d2ae37c78"
    }
  },
  {
    "walk": "payroll-week44-walkthrough.spec.ts",
    "what": "Susan's week, start to finish: sign in, the note, both entrances, the finding, a correction, approve, the deduction list, the panes. Plus a real Employee Hours export through the real input.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/app/services/fragments/platform_defaults.py": "d2d825992b7acb893cad3218370a4892695473853caafc7b1cee57feda43395d",
      "../backend/app/services/payroll/hours_import.py": "a613bfd4716eddb82f48c8ca92a5c192822de19462c5bb454720a5c4fdaf417e",
      "../backend/app/services/payroll/punch_findings.py": "ce2e26b17e637014cbc01d0e1f62f665e4975f9d8a74cf84a58fa67d304268c6",
      "../backend/app/services/payroll/punch_import.py": "39898679487b486585d62e6101dfb04f20602db0fb01c1e20d13fa1ce1f7631a",
      "../backend/app/services/payroll/service.py": "7aefa002a48ea4008db5a324f82809077f16e6f0a088fa087295a1951e60822d",
      "../backend/app/services/payroll/week_findings.py": "90611993ffc504b5d422744855f80cf3ca5d6de5615193d68565c322f59e417f",
      "../backend/app/services/payroll/week_focus.py": "c23ff52bff22083e62afb493a8c2d2e8119cf0f07695cd7fb9225b8d533cae78",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/App.tsx": "dd29cfe2924338a65c01ecb3dec77a8662e1bdbba7d7dcb0fc4703171fbd03fa",
      "src/components/layout/limited-shell.tsx": "768c5ddc6adc319d9065adc2471c3d44d816c8c2563e47689a2206840d397074",
      "src/components/layout/tenant-shell.tsx": "91b2f54ed5e5bd9f60adcfed4403f0c699c54f169cd48c02f2675fd4a258b5e5",
      "src/components/payroll/WeekFilesStep.tsx": "f5a2221d079855f8438d53b3133847726a210795555505410c391387192ac9d6",
      "src/components/payroll/WeeklyPayrollCore.tsx": "64f0bca277832a2b26cc99ba30cc26052a6eb9a86463c5438c4f395ff66ee474",
      "src/components/payroll/panes/PayrollPaneStack.tsx": "d4d31133681d201c82d43f3deca9204935257669b29320d2b7294706ec368aba",
      "src/components/payroll/panes/VacationPaneBody.tsx": "baa400a5c1b6d6ada22b2b55d7cd79327c68406c26e9b106390fe77bf44dbba5",
      "src/components/payroll/panes/panes.tsx": "32f5ff8c071c26804ce7ea2ec34868e92cb95d73600846d0c938345046f2a12e",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "tests/local/payroll-week44-walkthrough.spec.ts": "c8f1d4caba6913de2f0b162ec3c5a09bca647efb484fd7ac2309f578174275fd"
    }
  },
  {
    "walk": "person-walkthrough.spec.ts",
    "what": "Reaching a person with NO week in sight, and recording what is true of them. Production, 2026-12-19: `EmployeeStatusRow` and `UnionMembershipRow` were both shipped and both lived inside a pane that opens only from the week table — which lists people with hours THAT week. So the eight people whose records needed changing (six not paid for months, one on comp, one never on the roster) could be reached by no route at all. This walk uploads nothing: if any step needed a week, the surface would not have fixed what it exists to fix. It found that `setUnionMembership` sent no form content type, so every union save had always been a silent no-op — invisible until the control became reachable.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/app/api/routes/payroll_reports.py": "f0ca487204b8897d52d268bc5aa5053a1cb0c023997a8d1954bf443e6cc74b95",
      "../backend/app/services/opas/capabilities.py": "347a226d5009879b7afbb90fd7ae8a224c93c1ec8f06223daf0208c97765e8ed",
      "../backend/app/services/payroll/people.py": "1236d1a58e93d89d0f0422ff4a9af5fec5d96a2e010e34f2b0d7df80de38c7c6",
      "../backend/app/services/payroll/person_phrase.py": "55ff7ab465eb7b83166ed862160ea37ba7746fce1da8ad1e9c215a9b1e0f79a5",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/components/payroll/PeopleList.tsx": "b7ab163e66cc7acc67e8501776fc47530633df0980bd6c62e850fa76b9ae1944",
      "src/components/payroll/PersonPane.tsx": "58dd70742a72540c65e98ffd53beb5f7e93179e82fcf6b8786b3cd1fcdd02d1d",
      "src/components/payroll/panes/EmployeeStatusRow.tsx": "b46eceb5f4abe7c4f725ec7a928711d5df5b3a8ba5dd606293bada9d1ab0f908",
      "src/components/payroll/panes/UnionMembershipRow.tsx": "d8b6cac08df6696a6da33bffc4103dc67855cd11d60ded567a2ebe9f8ca07f2c",
      "src/lib/payroll/figures.ts": "6fe74665f53638eb047fc1291d7774f0d6c23a40ce2ba265eba3ad60ecebb06d",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "src/pages/payroll/payroll-people.tsx": "f77339bcf72eb902d1c1264fab9cac35958e43e4c70f66e412ec5cd963229bb8",
      "tests/local/person-walkthrough.spec.ts": "f41068a89fa53837e90677192448656ba0b1900dfe1fc4c480f25d5d9ec6c5d7"
    }
  },
  {
    "walk": "register-backfill-walkthrough.spec.ts",
    "what": "Card 2's reply on the upload that inserts NOTHING: every check a duplicate, and the rate count the only number that says the backfill worked. The page had no walk at all until #53's rates_written reached no surface.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/app/services/payroll/rate_writer.py": "37c7f06f34314ae07375b9ab360c8c951334c9de572db2133140d59f18348765",
      "../backend/app/services/payroll/register_import.py": "a2159a3312a9876e0e5c115775fe63a6bd7deef459939b746d1be7c230e4639f",
      "../backend/app/services/payroll/register_rates.py": "e3e60d6375dea9ab977145c8d48bdcf2ac2fbf768947dfb7461701656bb35c0b",
      "../backend/scripts/seed_register_backfill_walkthrough.py": "4ea75e1c88178750049fbdcafad79e41d5f7106c84409d3efb74a1f49518426a",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "src/lib/payroll/setup-api.ts": "942d714c6ac26637c26f0656d3f193839017dae873fd3dccd6cedece1f7c90b1",
      "src/pages/payroll/payroll-setup.tsx": "31318abbede02488040c12bfc120a777c5daea03eee592ccf083c8bfc51ee625",
      "tests/local/register-backfill-walkthrough.spec.ts": "99edf39e1de1995259172b20b8c3a2feddf5cb8e3742f51f05ad45e2684735a6"
    }
  },
  {
    "walk": "register-match-walkthrough.spec.ts",
    "what": "Week 44's REAL register against the dues Susan approved: card 2 loads the year register, the real hours go into week 44, and the Focus shows the comparison. The endpoint `explain_dues_difference` never had — ten callers, all of them tests, and a section that said no endpoint served it.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/app/services/payroll/department.py": "715500bc7e7f817141f6f104f3674c87dc43686d78925016c1ef9ee6713e4a4a",
      "../backend/app/services/payroll/dues_eligibility.py": "5f861beae09b45689eacb2e38205c85655e9c39d54781341807dbe49435c324b",
      "../backend/app/services/payroll/input_sheet.py": "d46f7ce8a5e12d5fbcb1ed3a3dd7cf15897bae691067e6bcd3b9591e56660aaf",
      "../backend/app/services/payroll/monthly_dues_report.py": "c2008f98a858ea39a78fec9ee9794b2d662ac026ca4095d03cf851fdff1a0d87",
      "../backend/app/services/payroll/overtime_rules.py": "024e69564f08386db1ef13505520134c7b388b3c0dad4c6f018310662498af35",
      "../backend/app/services/payroll/rate_writer.py": "37c7f06f34314ae07375b9ab360c8c951334c9de572db2133140d59f18348765",
      "../backend/app/services/payroll/register_import.py": "a2159a3312a9876e0e5c115775fe63a6bd7deef459939b746d1be7c230e4639f",
      "../backend/app/services/payroll/register_match.py": "02f1c1fbad0d32abbde60cc720acc068c52d6e98a1dc15fe37ff548bf988715e",
      "../backend/app/services/payroll/register_parser.py": "e78dfb6398d2b160772f8b0855a939b139be9eabf3e90f753e98229f52797200",
      "../backend/app/services/payroll/service.py": "7aefa002a48ea4008db5a324f82809077f16e6f0a088fa087295a1951e60822d",
      "../backend/app/services/payroll/union_membership.py": "2f159fe99eb6386ddeb63db7b26a0d8f7fc5844ced0b26d52279fad3edd54f75",
      "../backend/app/services/payroll/week_findings.py": "90611993ffc504b5d422744855f80cf3ca5d6de5615193d68565c322f59e417f",
      "../backend/app/services/payroll/week_misc.py": "14786b397477a2a225d4aea392872ea2392a813501be380969edaf6a04fe970b",
      "../backend/app/services/payroll/weekly_overtime.py": "4af20748c0835a9786289e3f9b05433a0d5cd44decee0f9bf76008d00b08d778",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/components/payroll/InputSheet.tsx": "612cfec91bc3a7accd92ae52b11ca0d99f9d41b09aa848e652be69e80792a427",
      "src/components/payroll/WeekFilesStep.tsx": "f5a2221d079855f8438d53b3133847726a210795555505410c391387192ac9d6",
      "src/components/payroll/WeeklyPayrollCore.tsx": "64f0bca277832a2b26cc99ba30cc26052a6eb9a86463c5438c4f395ff66ee474",
      "src/components/payroll/panes/UnionMembershipRow.tsx": "d8b6cac08df6696a6da33bffc4103dc67855cd11d60ded567a2ebe9f8ca07f2c",
      "src/components/payroll/panes/panes.tsx": "32f5ff8c071c26804ce7ea2ec34868e92cb95d73600846d0c938345046f2a12e",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "src/pages/payroll/payroll-setup.tsx": "31318abbede02488040c12bfc120a777c5daea03eee592ccf083c8bfc51ee625",
      "src/styles/weekly-dues-print.css": "413cbc5e3bb6e2f937861f161300bad56dc393ac320d51230137ac8d41bfd095",
      "tests/local/register-match-walkthrough.spec.ts": "0066aedadbe2c5d92640dd7e4c754fed91c1a74b6842f700a9c09d3dc394c5f9"
    }
  },
  {
    "walk": "union-form-walkthrough.spec.ts",
    "what": "The R-115: filling to sent, the print view, the copies record, and a copy going stale underneath a figure.",
    "verified_on": "2026-12-22",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "fingerprints": {
      "../backend/app/services/outgoing_copies/service.py": "310bbc7511dfe527b411d0e6c92a4d9b0c8ac18278f8922ecb8a2ca6b6c73dd5",
      "../backend/app/services/payroll/r115.py": "bcc59780ae342380fe0b187afc9f4ab4c9005117fb68cf316ca8daf62b373fa5",
      "../backend/app/services/payroll/r115_form.py": "09ea1c5300081c039044490313cdf4826446d51f4fd538a7129ef29cba377625",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/components/payroll/UnionFormCore.tsx": "aba457fccc5497c6e1d8d24a44119a593736eb91c80ad8caedf8550aa0337b53",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "tests/local/union-form-walkthrough.spec.ts": "ddbe3013de9413bbab8724275171c0e70f710b61e45c847e130515634dd46713"
    }
  },
  {
    "walk": "vacation-pay-walkthrough.spec.ts",
    "what": "Vacation pay: the note line, the working with the rate's derivation (900.46 + 75.00 at a rate truncated to 4dp), approving both lines, and the line withdrawing afterwards.",
    "verified_at_commit": "c62dc8ddce7f7924d5e907e956227d5ba52f250f",
    "verified_on": "2026-12-22",
    "fingerprints": {
      "../backend/app/services/fragments/platform_defaults.py": "d2d825992b7acb893cad3218370a4892695473853caafc7b1cee57feda43395d",
      "../backend/app/services/payroll/engine.py": "7ad9cabaf72c13b4cdd00d737d1823fdca564f19d3d4501037587b248bca32c0",
      "../backend/app/services/payroll/vacation": "2542b1baf82f0b6c3e0012edf343ec34e68bbde155ee24267930ec1422c01e7b",
      "../backend/scripts/seed_week44_walkthrough.py": "6f33d9d9135cf1af0f597df3bcbb726716e04a3440f235d4e24c124ab57424d1",
      "src/components/payroll/VacationPayCore.tsx": "0a345ca7e9da0c2ffac328d03a37ef0757acb1b1c7dd862982ea79f993a2e528",
      "src/components/payroll/panes/VacationPaneBody.tsx": "baa400a5c1b6d6ada22b2b55d7cd79327c68406c26e9b106390fe77bf44dbba5",
      "src/lib/payroll/focus-api.ts": "7d73e3a048e1a9acd5b9d64daec835347077e3b676fa7009cf1b99f30eb75273",
      "src/pages/note/NotePage.tsx": "29abf70c0d4bfbc5a14c083ef2c306231f78b829884ee59acdcc6062fc6bc8a8",
      "tests/local/vacation-pay-walkthrough.spec.ts": "785bf638960eaeefb815b134b6faa54c8a49484d93dc39a22c3081eb2ce6a2b4"
    }
  }
]
```
<!-- walks:end -->

## Not walks, and deliberately not stamped

⚠️ **[SUPERSEDED 2026-12-10 — ALL THREE ARE NOW STAMPED WALKS, AND THIS
SECTION IS EMPTY.** The paragraph below is preserved because it was the live
rule until James's 2026-12-10 ruling: *"Any Playwright spec that signs in or
runs a seed is a walk and gets stamped (dark-mode-probe, focus-contrast,
grey-contrast included). The membership test finds them by those behaviours,
not the `*-walkthrough` suffix."* `dark-mode-probe` and `grey-contrast` were
stamped that day; `focus-contrast` was declared NOT_YET_STAMPED because its
`funeral-scheduling` case could not sign in anywhere, and it is stamped today
now that it runs 26/26. **This section's claim outlived the rule it described
by one ruling — it still read "deliberately not stamped" while two of the three
carried stamps twelve lines above it.**]**

> `focus-contrast.spec.ts`, `grey-contrast.spec.ts` and `dark-mode-probe.spec.ts`
> are measurement harnesses, not walks: they photograph and measure rather than
> asserting a journey, and they are re-run when a token moves. The guard's
> membership check covers `*-walkthrough.spec.ts` only, which is the boundary it
> states rather than one a reader has to infer.
