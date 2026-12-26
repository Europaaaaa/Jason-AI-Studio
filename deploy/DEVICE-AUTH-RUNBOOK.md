# Private-device access candidate (0.9.2)
This is code-only work; no real deployment or paid activity is included.
The approved login CSS remains available for password mode. Device mode always
requires the existing private HTTPS origin, server-only proof, exactly three
authorized WireGuard peer IPs, a real source match and an existing secure
password file. The password is unchanged. Clients never receive the proof.
A verified device obtains its own secure session via /api/access. The web
application enters the desk automatically; authenticated writes still need
same origin and the per-session CSRF token. The session is bound to the peer,
not portable to other devices. Untrusted access is denied, even with cookies.
Password fallback is available by reverting the configuration, not by weakening
device mode. Device keys must be revocable; copied or stolen device keys are
equivalent to the paired device, so never share them.

Operator procedure:
1. Confirm the actual service code/data paths and systemd user, existing private
   interface and TLS site, unique peer AllowedIPs /32, no IP address translation
   or real_ip trust rules changing those sources, no alternate upstream exposure,
   and port 18641 bound only to 127.0.0.1. No changes to VPN/APKs/actual passwords.
2. Privately back up service.env and the exact effective nginx site/include with
   identical ownership and restrictive permissions. Preserve originals and
   verify checksums. No database migration. Verify existing data directory
   metadata and integrity with approved procedures; do not print secrets.
3. Verify candidate checksums. Stop ONLY the Studio backend briefly. Use
   python3 -B deploy/apply-device-auth-code.py apply /ACTUAL/CODE /INDEPENDENT/NEW/BACKUP
   from the unpacked candidate. Script will reject unknown baseline, symlinks
   or missing files, write verified original backup, atomically update code,
   and restore its own writes on failure. It does not touch configurations.
4. Generate a fresh server-only proof (openssl rand -hex 32). Insert it into
   the root-only service env and a root-only nginx include, not shell output,
   command history, response bodies, client files or GitHub. Configure exactly
   the THREE existing peer IPv4s using STUDIO_DEVICE_PEERS comma-separated and
   STUDIO_DEVICE_AUTH=1. In the EXISTING private TLS site's location insert
   device-auth-nginx.inc semantics using those identical peer values; overwrite
   both headers and use exact allow/deny. Keep original HTTPS, origin checks,
   proxy forwarding rules, certificate and loopback upstream. nginx -t must pass.
5. Start only Studio backend and reload validated nginx. Check from each
   paired device /api/access => authenticated true, device_authenticated true,
   password_required false and new Secure HttpOnly SameSite=Strict __Host-cookie.
   Check that requests without a valid session or CSRF cannot mutate, anonymous
   traffic outside the device allowlist is denied, and no generation or billing
   switches changed. Confirm real desktop renders desk, and label unverified
   physical mobile devices. Do not use or print live password/cookie/proof.
6. If any verification fails, stop Studio backend; restore env and nginx
   configuration backups (nginx -t before reload); run
   python3 -B deploy/apply-device-auth-code.py rollback /ACTUAL/CODE /INDEPENDENT/NEW/BACKUP
   with the same original backup. Start only Studio and reload nginx; verify
   private password gate and sessions, original file hashes and workspace.
   Faster disable-only rollback can set STUDIO_DEVICE_AUTH=0, restore prior
   nginx rules and restart backend; code remains but ordinary password mode
   is used. Original password file was not touched in any case.

Verification: regression 50 tests incl real TLS in a temporary Python proxy
using real TCP loopback test identities; ingress overwrite behavior was simulated,
not the actual deployed nginx binary (absent from this environment); actual
server nginx and device connectivity must be separately tested.
