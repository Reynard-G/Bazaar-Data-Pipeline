const text = new TextDecoder(), SIGNING = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" };
const bytes = (part: string) => Uint8Array.from(atob(part.replaceAll("-", "+").replaceAll("_", "/")), (letter) => letter.charCodeAt(0));
const read = (part: string) => JSON.parse(text.decode(bytes(part)));

/** Whether Google signed this identity token for this account and this audience, and it is still valid. */
export async function isSignedIn(token: string, account: string, audience: string) {
  try {
    const [head, body, signature] = token.split(".") as [string, string, string], { alg, kid } = read(head), claims = read(body);
    if (alg !== "RS256" || claims.iss !== "https://accounts.google.com" || claims.aud !== audience || claims.email !== account || claims.email_verified !== true || !(claims.exp * 1000 > Date.now())) return false;
    const { keys }: { keys: (JsonWebKey & { kid: string })[] } = await (await fetch("https://www.googleapis.com/oauth2/v3/certs")).json();
    const key = await crypto.subtle.importKey("jwk", keys.find((key) => key.kid === kid)!, SIGNING, false, ["verify"]);
    return await crypto.subtle.verify(SIGNING, key, bytes(signature), new TextEncoder().encode(`${head}.${body}`));
  } catch {
    return false;
  }
}
