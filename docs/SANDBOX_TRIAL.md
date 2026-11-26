# Trial with your own test Azure DevOps organisation and GitHub account

Before connecting the pilot, try every flow end to end with accounts you own: a test Azure DevOps
organisation and a test GitHub repository, both holding a **synthetic** SAP Commerce repository
(no customer code, no real data). When everything below passes, connect the pilot the same way.

Time: about an hour. Results go into [P13_REPORT.md](validation/P13_REPORT.md) (Azure DevOps) and
[P06_REPORT.md](validation/P06_REPORT.md) (GitHub).

Safety rules for the trial:
- Use the synthetic repository only.
- Create tokens that expire within days, for the test organisation only.
- Enter tokens only in refactorX or on Render, never in chat or documents.
- Revoke them when done.

## 0. Before you start

1. **refactorX on Render runs the latest code.**
   - In the Render dashboard, open the service → **Events**. The latest deploy should be live for
     commit `b08b331` or later.
   - Open the service's address and sign in with `CRP_ACCESS_TOKEN` (Render → service →
     **Environment**).
   - Its address is where Azure DevOps and GitHub send events. refactorX sets it automatically
     from Render's host name.
2. **The free service sleeps after 15 idle minutes.** Open the site a minute before each step that
   sends events.
   - Azure DevOps retries a notification that times out or gets 502/503/504, up to eight times
     with growing delays.
   - Other failures put the subscription on probation, and repeated failures disable it. The
     subscription's **History** in Azure DevOps shows each request and answer
     ([Microsoft: troubleshoot service hooks](https://learn.microsoft.com/en-us/azure/devops/service-hooks/troubleshoot?view=azure-devops)).
   - GitHub does not resend webhooks automatically: redeliver from the App's **Advanced** tab or
     use **Review pull request** in refactorX.
3. **Create the synthetic repository** on your Mac, from the refactorX folder:

   ```sh
   uv run crp-dev trial-repo ~/refactorx-trial
   ```

   It has two branches:
   - `main`: the starting point;
   - `trial/erp-change`: one commit whose pull request shows new problems and SAP Commerce
     changes.

   Expected review of that pull request:
   - **2 new problems** in `OrderStatus.java` (strings compared with `==`);
   - **3 SAP Commerce changes**:
     - item attribute `Order.deliveryInstructions` removed;
     - process transition `order-process:checkFraud:OK` now goes to `waitForErp`;
     - configuration `shop.fraud.threshold` value changed.

## A. Azure DevOps

1. **Organisation and project.**
   - Sign in at [dev.azure.com](https://dev.azure.com) and create an organisation (for example
     `yourname-refactorx-trial`).
   - Create a private project `refactorx-trial` with Git.
2. **Push the synthetic repository.** In the project: **Repos → Files** shows the empty default
   repository and its clone address. Then run:

   ```sh
   cd ~/refactorx-trial
   git remote add azure https://dev.azure.com/<organisation>/refactorx-trial/_git/refactorx-trial
   git push azure main trial/erp-change
   ```

3. **A token for the trial.** **User settings → Personal access tokens → New token**:
   - Organization: only the trial organisation.
   - Expiration: 7 days.
   - Scopes (Custom defined):
     - **Code: Read**;
     - **Code: Status**;
     - **Pull Request Threads: Read & write**.

   Copy the token once.
4. **Connect refactorX.** In refactorX:
   - **Administration → Repositories → Connect Azure DevOps**.
   - Address: `https://dev.azure.com/<organisation>`; **Personal access token**; paste;
     **Test and connect**.
   - Expect the organisation card with `refactorx-trial/refactorx-trial`, **Connected**, and
     under *Connection details*: "Token ending …", REST API version 7.1.
5. **Connect a project.**
   - Create a refactorX project "Trial Azure DevOps" → **Settings → Connect a repository** →
     choose it under *Azure DevOps* → **Connect and review**.
   - Expect a review of `main` under **Uploads**. It completes in a few minutes on the free
     plan.
   - The repository card says either "Azure DevOps tells refactorX about pushes and pull
     requests" (hooks created automatically) or "Azure DevOps does not yet tell refactorX about
     changes".
   - The token above has no service-hook scope, so expect the second message. That tests the
     manual path:
     - Open *Set it up by hand*, choose **Show the password**.
     - In Azure DevOps **Project settings → Service hooks → + → Web Hooks**, create three
       subscriptions:
       - *Pull request created*;
       - *Pull request updated*;
       - *Code pushed*.
     - Filter each to the repository. Use the address, user `refactorx` and that password. Keep
       *Resource details to send* at **All**.
     - Use **Test** on one subscription. refactorX answers 200, and the History shows it.
   - Optional, to test automatic creation: replace the sign-in (**Replace sign-in**) with a
     short-lived *Full access* token for the trial organisation. Then use **Try again** on the
     project's repository card. Remove the manual subscriptions afterwards to avoid duplicates.
6. **Allow posting.** In the project, open **Settings** → tick **Post a status and one summary
   comment on Azure DevOps** → **Save settings**. Leave *Mark the status failed* at "Never fail".
7. **Open the pull request.** In Azure DevOps: **Repos → Pull requests → New pull request** from
   `trial/erp-change` into `main` → **Create**. Within a few minutes:
   - refactorX lists "Pull request #1", Complete, "Posted to Azure DevOps". The review page shows
     2 new problems and **3 SAP Commerce changes** with file locations.
   - In the Azure DevOps pull request:
     - a status `refactorx/review` (succeeded: report only);
     - one comment from the token's user, starting "2 new problems in this pull request" and
       listing "SAP Commerce changes (3)".
8. **Push again.** Edit `README.md` on the branch in the web editor and commit.
   - Expect a second review.
   - The status is posted on update 2.
   - The **same** comment is edited, not a new one.
9. **Optional branch policy.** **Project settings → Repositories → refactorx-trial → Policies →
   main → Status checks → +**: status `refactorx/review`, **Optional**. The pull request shows
   it.
10. **Stop and recover.**
    - Abandon the pull request: refactorX's running review of it stops.
    - Revoke the token in Azure DevOps, then run **Review latest commit** in refactorX. The
      review fails and the organisation shows **Needs attention**.
    - Create a new token, **Replace sign-in**: the organisation is connected again.
11. **Optional: Microsoft Entra app.**
    - Register an app in your Microsoft Entra tenant and create a client secret.
    - Add the app's service principal to the trial organisation (**Organization settings →
      Users**) with access to the project.
    - **Replace sign-in** with *Microsoft Entra app*. The card shows "Entra app …".
12. **Clean up.**
    - In refactorX, **Remove** the organisation; this deletes the hooks refactorX created.
    - Delete manual subscriptions and revoke tokens.
    - Delete the trial organisation if you like.

## B. GitHub

1. Create a **private** test repository on your account (no README), then run:

   ```sh
   cd ~/refactorx-trial
   git remote add github https://github.com/<you>/refactorx-trial.git
   git push github main trial/erp-change
   ```

2. Register your own GitHub App with the Render address and add its settings on Render. Follow
   [GITHUB.md](GITHUB.md) sections 1–2. Install it on the test repository only.
3. **Administration → Repositories → Install on GitHub → Confirm access.** The account appears
   with the repository.
4. Create a refactorX project "Trial GitHub", connect the repository (it is grouped under
   *GitHub*), then allow **Post a check and one summary comment on GitHub**.
5. Open a pull request from `trial/erp-change` into `main`. Expect:
   - a check **refactorX** (neutral: never fails unless you set a threshold);
   - annotations on `OrderStatus.java`;
   - one comment listing the SAP Commerce changes.
6. Push again. The same comment is edited.
7. Optional: allow fix pull requests and open one from a validated fix (P06 live checklist in
   [P06_REPORT.md](validation/P06_REPORT.md)).

## C. What to send back

For each line: **pass** or **fail**, and what you saw if it failed. Never send tokens, passwords
or screenshots that show them.

| # | Check |
|---|---|
| A4 | Connect with a token: organisation and repository listed; version 7.1 |
| A5 | First review of `main` completes |
| A5 | Hooks: automatic or manual. With manual set-up, the Test call returns 200 |
| A7 | Pull request reviewed: 2 new problems and 3 SAP Commerce changes on the review page |
| A7 | Status `refactorx/review` on the pull request; summary comment present |
| A8 | Second push: new review, status on update 2, the same comment edited |
| A9 | Optional status-check policy shows `refactorx/review` |
| A10 | Revoked token → Needs attention → Replace sign-in → connected |
| A11 | Optional: Entra app sign-in works |
| B3 | GitHub App installed and linked |
| B5 | Check run, annotations and one comment with SAP Commerce changes |
| B6 | Second push edits the same comment |

These cover the live-check items in [AZURE_DEVOPS.md §8](AZURE_DEVOPS.md) and the P06 GitHub
live check (K-P06-01). Once they pass, the pilot organisation is connected with the same steps,
using an Entra app or a token with only the scopes in A3.
