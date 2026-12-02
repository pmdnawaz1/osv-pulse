const encoder = new TextEncoder();

function base64UrlEncode(input: ArrayBuffer | Uint8Array): string {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function pemToDer(pem: string): ArrayBuffer {
  const body = pem
    .replace(/-----BEGIN [^-]+-----/g, "")
    .replace(/-----END [^-]+-----/g, "")
    .replace(/\s/g, "");
  const binary = atob(body);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

export async function createAppJwt(appId: string, privateKeyPem: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "pkcs8",
    pemToDer(privateKeyPem),
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const now = Math.floor(Date.now() / 1000);
  const header = base64UrlEncode(encoder.encode(JSON.stringify({ alg: "RS256", typ: "JWT" })));
  const payload = base64UrlEncode(
    encoder.encode(
      JSON.stringify({ iat: now - 60, exp: now + 540, iss: appId.trim() }),
    ),
  );
  const signingInput = `${header}.${payload}`;
  const signature = await crypto.subtle.sign(
    "RSASSA-PKCS1-v1_5",
    key,
    encoder.encode(signingInput),
  );
  return `${signingInput}.${base64UrlEncode(signature)}`;
}

async function githubRequest(
  jwt: string,
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  return fetch(`https://api.github.com${path}`, {
    ...init,
    headers: {
      authorization: `Bearer ${jwt}`,
      accept: "application/vnd.github+json",
      "content-type": "application/json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "osv-pulse-edge-router",
      ...init.headers,
    },
  });
}

export async function findInstallation(
  jwt: string,
  owner: string,
  repo: string,
): Promise<number | null> {
  const response = await githubRequest(
    jwt,
    `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/installation`,
  );
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`installation lookup returned HTTP ${response.status}`);
  const data = (await response.json()) as { id?: number };
  return typeof data.id === "number" ? data.id : null;
}

export async function createRepoToken(
  jwt: string,
  installationId: number,
  repo: string,
): Promise<string> {
  const response = await githubRequest(
    jwt,
    `/app/installations/${installationId}/access_tokens`,
    {
      method: "POST",
      body: JSON.stringify({ repositories: [repo] }),
    },
  );
  if (!response.ok) throw new Error(`token request returned HTTP ${response.status}`);
  const data = (await response.json()) as { token?: string };
  if (!data.token) throw new Error("token response contained no token");
  return data.token;
}
