import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { createAppJwt, createRepoToken, findInstallation, pemToDer } from "../src/lib/app-auth";

let privatePem = "";
let publicKey: CryptoKey | undefined;

function toPem(data: ArrayBuffer, label: string): string {
  const bytes = new Uint8Array(data);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  const base64 = btoa(binary).match(/.{1,64}/g)?.join("\n") ?? "";
  return `-----BEGIN ${label}-----\n${base64}\n-----END ${label}-----\n`;
}

function fromBase64Url(value: string): ArrayBuffer {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(normalized + "=".repeat((4 - (normalized.length % 4)) % 4));
  const copy = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) copy[i] = binary.charCodeAt(i);
  return copy.buffer;
}

beforeAll(async () => {
  const pair = await crypto.subtle.generateKey(
    {
      name: "RSASSA-PKCS1-v1_5",
      modulusLength: 2048,
      publicExponent: new Uint8Array([1, 0, 1]),
      hash: "SHA-256",
    },
    true,
    ["sign", "verify"],
  );
  privatePem = toPem(await crypto.subtle.exportKey("pkcs8", pair.privateKey), "PRIVATE KEY");
  publicKey = pair.publicKey;
});

afterAll(() => {
  vi.unstubAllGlobals();
});

describe("pemToDer", () => {
  it("strips a PEM envelope", async () => {
    const der = pemToDer(privatePem);
    expect(der.byteLength).toBeGreaterThan(1000);
    const key = await crypto.subtle.importKey(
      "pkcs8",
      der,
      { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
      false,
      ["sign"],
    );
    expect(key.type).toBe("private");
  });
});

describe("createAppJwt", () => {
  it("produces a JWT with a valid RS256 signature", async () => {
    const jwt = await createAppJwt("12345", privatePem);
    const parts = jwt.split(".");
    expect(parts).toHaveLength(3);
    const header = JSON.parse(new TextDecoder().decode(fromBase64Url(parts[0])));
    const payload = JSON.parse(new TextDecoder().decode(fromBase64Url(parts[1])));
    expect(header).toEqual({ alg: "RS256", typ: "JWT" });
    expect(payload.iss).toBe("12345");
    expect(payload.exp - payload.iat).toBe(600);

    const valid = await crypto.subtle.verify(
      "RSASSA-PKCS1-v1_5",
      publicKey!,
      fromBase64Url(parts[2]),
      new TextEncoder().encode(`${parts[0]}.${parts[1]}`),
    );
    expect(valid).toBe(true);
  });
});

describe("findInstallation", () => {
  it("returns the installation id", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ id: 987 }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    expect(await findInstallation("jwt", "acme", "osv-pulse-runner")).toBe(987);
    expect(fetchMock.mock.calls[0][0]).toBe(
      "https://api.github.com/repos/acme/osv-pulse-runner/installation",
    );
  });

  it("returns null when the app is not installed", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 404 })));
    expect(await findInstallation("jwt", "acme", "osv-pulse-runner")).toBeNull();
  });
});

describe("createRepoToken", () => {
  it("requests a token scoped to one repository", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ token: "ghs_test", expires_at: "2026-01-01T00:00:00Z" }), {
        status: 201,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    expect(await createRepoToken("jwt", 987, "osv-pulse-runner")).toBe("ghs_test");
    const [, init] = fetchMock.mock.calls[0];
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ repositories: ["osv-pulse-runner"] });
    expect(init.headers.authorization).toBe("Bearer jwt");
  });
});
