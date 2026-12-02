import { afterEach, describe, expect, it, vi } from "vitest";
import { dispatchScan } from "../src/lib/dispatch";
import type { Env, ScanRequest } from "../src/types";

const env: Env = {
  GITHUB_WEBHOOK_SECRET: "webhook-secret",
  GITHUB_APP_ID: "12345",
  GITHUB_PRIVATE_KEY: "-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n",
  RUNNER_OWNER: "acme",
  RUNNER_REPO: "osv-pulse-runner",
  DISPATCH_EVENT_TYPE: "osv-pulse-scan",
};

const request: ScanRequest = {
  source: "osv-pulse",
  mode: "pr",
  event: "pull_request",
  action: "synchronize",
  deliveryId: "test-delivery",
  repository: { fullName: "acme/shop", owner: "acme", name: "shop" },
  headSha: "a".repeat(40),
  baseSha: "b".repeat(40),
  pr: { number: 9, headRef: "feature", baseRef: "main" },
  pusher: "developer",
  triggeredAt: "2026-11-20T00:00:00Z",
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("dispatchScan", () => {
  it("mints a token and sends the scan request to the runner", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: 987 }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ token: "ghs_scoped" }), { status: 201 }))
      .mockResolvedValueOnce(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("crypto", {
      ...globalThis.crypto,
      subtle: {
        ...globalThis.crypto.subtle,
        importKey: vi.fn().mockResolvedValue({}),
        sign: vi.fn().mockResolvedValue(new Uint8Array(32).buffer),
      },
    });

    const response = await dispatchScan(env, request);
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({ ok: true, mode: "pr" });

    const dispatchCall = fetchMock.mock.calls[2];
    expect(dispatchCall[0]).toBe(
      "https://api.github.com/repos/acme/osv-pulse-runner/dispatches",
    );
    expect(dispatchCall[1].headers.authorization).toBe("Bearer ghs_scoped");
    const body = JSON.parse(dispatchCall[1].body);
    expect(body.event_type).toBe("osv-pulse-scan");
    expect(Object.keys(body.client_payload).length).toBeLessThanOrEqual(10);
    expect(body.client_payload).toEqual({
      source: request.source,
      mode: request.mode,
      repository: request.repository,
      headSha: request.headSha,
      baseSha: request.baseSha,
      pr: request.pr,
      deliveryId: request.deliveryId,
    });
  });

  it("fails clearly when the app is not installed on the runner", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 404 })));
    vi.stubGlobal("crypto", {
      ...globalThis.crypto,
      subtle: {
        ...globalThis.crypto.subtle,
        importKey: vi.fn().mockResolvedValue({}),
        sign: vi.fn().mockResolvedValue(new Uint8Array(32).buffer),
      },
    });
    const response = await dispatchScan(env, request);
    expect(response.status).toBe(502);
    expect(await response.json()).toMatchObject({ error: "app_not_installed_on_runner" });
  });
});
