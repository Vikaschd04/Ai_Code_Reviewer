import { useState } from "react";

import {
  describeError,
  type AzureDevOpsCredentialInput,
  type GitInstallation,
} from "../api/client";
import {
  connectAzureDevOps,
  removeAzureDevOps,
  replaceAzureDevOpsCredential,
  syncAzureDevOps,
} from "../api/endpoints";
import { formatRelative } from "../lib/format";
import { plural } from "../lib/labels";
import { Alert, Disclosure } from "./Common";
import { Icon } from "./Icon";

/** The repositories of one GitHub installation or Azure DevOps organisation. */
export function RepositoryTable({ installation }: { installation: GitInstallation }) {
  if (installation.repositories.length === 0) {
    return <p className="small muted">No repositories are shared with refactorX yet.</p>;
  }
  return (
    <div className="table-wrap">
      <table className="data-table">
        <caption className="visually-hidden">Repositories of {installation.account}</caption>
        <thead>
          <tr>
            <th scope="col">Repository</th>
            <th scope="col">Default branch</th>
            <th scope="col">Project</th>
          </tr>
        </thead>
        <tbody>
          {installation.repositories.map((repo) => (
            <tr key={repo.id} data-testid="git-repository">
              <th scope="row">
                <span className="row">
                  <span className="mono small">{repo.full_name}</span>
                  {repo.private && installation.provider === "github" ? (
                    <span className="chip">Private</span>
                  ) : null}
                  {repo.removed ? <span className="chip">No longer shared</span> : null}
                </span>
              </th>
              <td className="mono small">{repo.default_branch}</td>
              <td>
                {repo.project_id ? (
                  <a href={`#/projects/${repo.project_id}?tab=github`}>{repo.project_name}</a>
                ) : (
                  <span className="small muted">Not connected</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type Draft = {
  auth_kind: "pat" | "service_principal";
  token: string;
  tenant_id: string;
  client_id: string;
  client_secret: string;
};

const EMPTY: Draft = {
  auth_kind: "pat",
  token: "",
  tenant_id: "",
  client_id: "",
  client_secret: "",
};

function credential(draft: Draft): AzureDevOpsCredentialInput {
  return draft.auth_kind === "pat"
    ? { auth_kind: "pat", token: draft.token.trim() }
    : {
        auth_kind: "service_principal",
        tenant_id: draft.tenant_id.trim(),
        client_id: draft.client_id.trim(),
        client_secret: draft.client_secret,
      };
}

function ready(draft: Draft): boolean {
  return draft.auth_kind === "pat"
    ? draft.token.trim().length > 0
    : Boolean(draft.tenant_id.trim() && draft.client_id.trim() && draft.client_secret);
}

/** How refactorX signs in: a personal access token or a Microsoft Entra app. */
function CredentialFields({
  draft,
  onChange,
  name,
}: {
  draft: Draft;
  onChange: (next: Draft) => void;
  name: string;
}) {
  return (
    <div className="stack stack-sm">
      <fieldset className="choice-group stack stack-xs">
        <legend className="small">
          <strong>Sign in with</strong>
        </legend>
        <label className="checkbox-row small">
          <input
            type="radio"
            name={name}
            checked={draft.auth_kind === "pat"}
            onChange={() => {
              onChange({ ...draft, auth_kind: "pat" });
            }}
          />
          <span className="stack stack-xs">
            <span>Personal access token</span>
            <span className="secondary">For Azure DevOps Server, or to try refactorX quickly.</span>
          </span>
        </label>
        <label className="checkbox-row small">
          <input
            type="radio"
            name={name}
            checked={draft.auth_kind === "service_principal"}
            onChange={() => {
              onChange({ ...draft, auth_kind: "service_principal" });
            }}
          />
          <span className="stack stack-xs">
            <span>Microsoft Entra app</span>
            <span className="secondary">
              Recommended for Azure DevOps Services: not tied to a person.
            </span>
          </span>
        </label>
      </fieldset>
      <div className="form-grid">
        {draft.auth_kind === "pat" ? (
          <label>
            Personal access token
            <input
              type="password"
              autoComplete="off"
              value={draft.token}
              data-testid="ado-token"
              onChange={(event) => {
                onChange({ ...draft, token: event.target.value });
              }}
            />
          </label>
        ) : (
          <>
            <label>
              Directory (tenant) ID
              <input
                autoComplete="off"
                value={draft.tenant_id}
                onChange={(event) => {
                  onChange({ ...draft, tenant_id: event.target.value });
                }}
              />
            </label>
            <label>
              Application (client) ID
              <input
                autoComplete="off"
                value={draft.client_id}
                onChange={(event) => {
                  onChange({ ...draft, client_id: event.target.value });
                }}
              />
            </label>
            <label>
              Client secret
              <input
                type="password"
                autoComplete="off"
                value={draft.client_secret}
                onChange={(event) => {
                  onChange({ ...draft, client_secret: event.target.value });
                }}
              />
            </label>
          </>
        )}
      </div>
      <Disclosure summary="What access refactorX needs">
        <ul className="small secondary stack stack-xs">
          <li>To review: read code (Code: Read).</li>
          <li>
            To post results, once a project allows it: Code: Status, and Pull Request Threads: Read
            &amp; write for the summary comment.
          </li>
          <li>
            To be told about pushes and pull requests: permission to edit service-hook subscriptions
            in the project. Without it, you set them up by hand.
          </li>
          <li>The sign-in is tested before it is saved, stored encrypted and never shown again.</li>
        </ul>
      </Disclosure>
    </div>
  );
}

/** Workspace admins: connect an Azure DevOps organisation or Server collection. */
export function AzureDevOpsConnect({
  workspaceId,
  serverHosts,
  onConnected,
}: {
  workspaceId: string;
  serverHosts: string[];
  onConnected: (installation: GitInstallation) => void;
}) {
  const [url, setUrl] = useState("");
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <section className="card stack" aria-labelledby="ado-title" data-testid="ado-connect">
      <div className="stack stack-xs">
        <h2 id="ado-title" className="card-title">
          <Icon name="branch" size={16} /> Connect Azure DevOps
        </h2>
        <p className="card-sub">
          refactorX reads code. It posts statuses or comments only in projects where an admin
          switches that on, and it never completes a pull request.
        </p>
      </div>
      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          setBusy(true);
          setError(null);
          connectAzureDevOps(workspaceId, { url: url.trim(), ...credential(draft) }).then(
            (installation) => {
              setBusy(false);
              setUrl("");
              setDraft(EMPTY);
              onConnected(installation);
            },
            (caught: unknown) => {
              setError(describeError(caught));
              setBusy(false);
            },
          );
        }}
      >
        <label className="field">
          Organisation address
          <input
            type="url"
            inputMode="url"
            placeholder="https://dev.azure.com/your-organisation"
            value={url}
            data-testid="ado-url"
            onChange={(event) => {
              setUrl(event.target.value);
            }}
          />
          <span className="small muted">
            {serverHosts.length > 0
              ? `Azure DevOps Services, or a collection on ${serverHosts.join(", ")}.`
              : "Azure DevOps Services. Azure DevOps Server needs refactorX inside your network."}
          </span>
        </label>
        <CredentialFields draft={draft} onChange={setDraft} name="ado-auth-new" />
        <div className="row">
          <button
            type="submit"
            className="btn btn-primary btn-sm"
            disabled={busy || !url.trim() || !ready(draft)}
            data-testid="ado-submit"
          >
            {busy ? "Checking…" : "Test and connect"}
          </button>
        </div>
      </form>
      {error ? <Alert tone="bad">{error}</Alert> : null}
    </section>
  );
}

/** One connected Azure DevOps organisation: its sign-in (never the secret) and repositories. */
export function AzureDevOpsOrganisation({
  workspaceId,
  installation,
  onChange,
}: {
  workspaceId: string;
  installation: GitInstallation;
  onChange: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"idle" | "credential" | "remove">("idle");
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [error, setError] = useState<string | null>(null);

  function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    action().then(
      () => {
        setBusy(false);
        setMode("idle");
        setDraft(EMPTY);
        onChange();
      },
      (caught: unknown) => {
        setError(describeError(caught));
        setBusy(false);
      },
    );
  }

  return (
    <section className="card stack" data-testid="ado-organisation">
      <div className="card-head">
        <div className="stack stack-xs">
          <h2 className="card-title">
            <Icon name="users" size={16} /> {installation.account}
          </h2>
          <p className="card-sub">
            Azure DevOps · {plural(installation.repositories.length, "repository", "repositories")}
            {installation.synced_at
              ? ` · list updated ${formatRelative(installation.synced_at)}`
              : ""}
          </p>
        </div>
        <div className="row">
          {installation.attention ? (
            <span className="badge badge-bad">
              <Icon name="alert" size={13} /> Needs attention
            </span>
          ) : (
            <span className="badge badge-ok">
              <Icon name="check" size={13} /> Connected
            </span>
          )}
        </div>
      </div>
      {installation.attention ? <Alert tone="warn">{installation.attention}</Alert> : null}
      <div className="row">
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={busy}
          onClick={() => {
            run(() => syncAzureDevOps(workspaceId, installation.id));
          }}
        >
          Refresh list
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={busy}
          data-testid="ado-replace"
          onClick={() => {
            setMode(mode === "credential" ? "idle" : "credential");
          }}
        >
          Replace sign-in
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={busy}
          onClick={() => {
            setMode("remove");
          }}
        >
          Remove
        </button>
      </div>
      {mode === "credential" ? (
        <form
          className="stack"
          onSubmit={(event) => {
            event.preventDefault();
            run(() =>
              replaceAzureDevOpsCredential(workspaceId, installation.id, credential(draft)),
            );
          }}
        >
          <CredentialFields
            draft={draft}
            onChange={setDraft}
            name={`ado-auth-${installation.id}`}
          />
          <div className="row">
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={busy || !ready(draft)}
            >
              {busy ? "Checking…" : "Test and save"}
            </button>
          </div>
        </form>
      ) : null}
      {mode === "remove" ? (
        <Alert tone="warn">
          <span className="stack stack-sm">
            <span>
              Removing {installation.account} stops reviews of its connected repositories and
              deletes the service hooks refactorX created. Earlier reviews and results stay.
            </span>
            <span className="row">
              <button
                type="button"
                className="btn btn-danger btn-sm"
                disabled={busy}
                onClick={() => {
                  run(() => removeAzureDevOps(workspaceId, installation.id));
                }}
              >
                Remove {installation.account}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  setMode("idle");
                }}
              >
                Cancel
              </button>
            </span>
          </span>
        </Alert>
      ) : null}
      <RepositoryTable installation={installation} />
      <Disclosure summary="Connection details">
        <ul className="small secondary stack stack-xs">
          <li>
            Address: <span className="mono wrap-anywhere">{installation.url}</span>
          </li>
          <li>Sign-in: {installation.credential_hint ?? "unknown"}</li>
          <li>REST API version: {installation.api_version ?? "unknown"}</li>
        </ul>
      </Disclosure>
      {error ? <Alert tone="bad">{error}</Alert> : null}
    </section>
  );
}
