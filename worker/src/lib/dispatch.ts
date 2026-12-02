import { createAppJwt, createRepoToken, findInstallation } from "./app-auth";
import type { Env, ScanRequest } from "../types";

function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

export async function dispatchScan(env: Env, request: ScanRequest): Promise<Response> {
  let token: string;
  try {
    const jwt = await createAppJwt(env.GITHUB_APP_ID, env.GITHUB_PRIVATE_KEY);
    const installationId = await findInstallation(jwt, env.RUNNER_OWNER, env.RUNNER_REPO);
    if (!installationId) {
      return json(
        { ok: false, error: "app_not_installed_on_runner", repo: env.RUNNER_REPO },
        502,
      );
    }
    token = await createRepoToken(jwt, installationId, env.RUNNER_REPO);
  } catch (error) {
    return json({ ok: false, error: "app_auth_failed", detail: String(error) }, 502);
  }

  const owner = encodeURIComponent(env.RUNNER_OWNER);
  const repo = encodeURIComponent(env.RUNNER_REPO);
  let response: Response;
  try {
    response = await fetch(`https://api.github.com/repos/${owner}/${repo}/dispatches`, {
      method: "POST",
      headers: {
        authorization: `Bearer ${token}`,
        accept: "application/vnd.github+json",
        "content-type": "application/json",
        "x-github-api-version": "2022-11-28",
        "user-agent": "osv-pulse-edge-router",
      },
      body: JSON.stringify({
        event_type: env.DISPATCH_EVENT_TYPE ?? "osv-pulse-scan",
        // GitHub allows at most 10 top-level client_payload properties.
        client_payload: {
          source: request.source,
          mode: request.mode,
          repository: request.repository,
          headSha: request.headSha,
          baseSha: request.baseSha,
          pr: request.pr,
          branch: request.branch,
          deliveryId: request.deliveryId,
        },
      }),
    });
  } catch (error) {
    return json({ ok: false, error: "dispatch_network_error", detail: String(error) }, 502);
  }

  if (!response.ok) {
    const detail = (await response.text()).slice(0, 500);
    return json({ ok: false, error: "dispatch_failed", status: response.status, detail }, 502);
  }

  return json({
    ok: true,
    mode: request.mode,
    repository: request.repository.fullName,
    headSha: request.headSha,
    deliveryId: request.deliveryId ?? null,
  });
}
