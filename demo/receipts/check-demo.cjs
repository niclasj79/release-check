// Independent fixture check; does not execute the Python CLI implementation.
// Run from the repository root: node demo/receipts/check-demo.cjs
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

function canonical(value) {
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (value !== null && typeof value === 'object') {
    return '{' + Object.keys(value).sort().map(key => JSON.stringify(key) + ':' + canonical(value[key])).join(',') + '}';
  }
  return JSON.stringify(value);
}
const digest = value => 'sha256:' + crypto.createHash('sha256').update(canonical(value)).digest('hex');
const fingerprint = raw => 'ed25519:' + crypto.createHash('sha256').update(raw).digest('hex').slice(0, 16);
const protectedFields = ['attestation_version', 'payload_type', 'payload_hash', 'signed_at', 'signed_by', 'key_id', 'public_key'];
const publicKey = crypto.createPublicKey(fs.readFileSync(path.join(__dirname, 'DEMO-public-key.pem')));
const anchor = fingerprint(Buffer.from(publicKey.export({format: 'jwk'}).x, 'base64url'));
const privateKey = crypto.createPrivateKey(fs.readFileSync(path.join(__dirname, 'DEMO-private-key.pem')));
assert.equal(crypto.createPublicKey(privateKey).export({format: 'jwk'}).x, publicKey.export({format: 'jwk'}).x);
console.log('Demo anchor: ' + anchor);
const policy = JSON.parse(fs.readFileSync(path.join(__dirname, 'demo-policy.json'), 'utf8'));
assert.deepEqual(policy.trusted_signers, [anchor]);
for (const [filename, expected] of [['genuine.json', 'valid_trusted'], ['tampered.json', 'invalid'], ['forged.json', 'valid_untrusted']]) {
  const receipt = JSON.parse(fs.readFileSync(path.join(__dirname, filename), 'utf8'));
  const raw = Buffer.from(receipt.public_key, 'base64');
  const key = crypto.createPublicKey({key: {kty: 'OKP', crv: 'Ed25519', x: raw.toString('base64url')}, format: 'jwk'});
  const header = Object.fromEntries(protectedFields.map(field => [field, receipt[field]]));
  const valid = digest(receipt.payload) === receipt.payload_hash && receipt.key_id === fingerprint(raw)
    && crypto.verify(null, Buffer.from(canonical(header)), key, Buffer.from(receipt.signature, 'base64'));
  const status = valid ? (fingerprint(raw) === anchor ? 'valid_trusted' : 'valid_untrusted') : 'invalid';
  assert.equal(status, expected);
  console.log(filename + ': ' + status + '; verdict=' + receipt.payload.verdict);
}
