# MailHunt opt-out service

This is an opt-out-only service. It neither subscribes contacts nor sends messages, and it does not record message opens. Deploy only after review and testing with owned test addresses.

- Create a D1 database and apply schema.sql.
- Copy wrangler.example.toml to wrangler.toml and set the real D1 database ID.
- Set ADMIN_TOKEN as a Worker secret (random, at least 32 characters). Never commit it or send it in chat.
- Deploy the Worker using your Cloudflare account and HTTPS endpoint.
- Enter the HTTPS origin and secret in MailHunt settings. Windows DPAPI encrypts the local configuration.
- For an already opted-in address, authenticated POST /api/token with {"email":"..."} creates a random capability. The HTTPS URL /u/{token} displays a confirmation form. A POST records an irreversible suppression; GET does not change subscription status.
- Authenticated POST /api/check returns {"suppressed":true|false}. The desktop currently supports an explicit single-address check, saving positive results permanently to the local stop list. A negative result is not evidence of consent.
- Test GET without changing status, explicit POST, repeated POST, invalid tokens, invalid secrets, and failed service responses with owned addresses before any deployment to customers.

There is no automatic Gmail campaign sending, link insertion, scheduled synchronization or mailbox reading in this change. These must not be considered active. Do not send marketing messages until consent, live suppression checks and unsubscribe behavior have been verified end to end. A remote negative result never clears a local suppression. The service does not authorize any sending.
