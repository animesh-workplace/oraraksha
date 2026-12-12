# License server setup (dev: 10.10.6.80)

Automated: `deploy/setup-license-server.sh` does steps 1-4 below (needs `mc`, admin RustFS creds in env).

Run these on the machine that hosts the OraRaksha API (the one serving `http://10.10.6.80/oraraksha/api`).
The desktop installer (dev build) expects the license API at `http://10.10.6.80/oraraksha/api/license/*`.

## 1. Create a dedicated read-only RustFS minting user
Use a RustFS admin account (not the bucket key shared in chat). With the MinIO-compatible `mc` client:

```bash
mc alias set rustfs http://10.10.6.80 <ADMIN_ACCESS_KEY> <ADMIN_SECRET_KEY>

cat > /tmp/ora-readonly.json <<'JSON'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow",
 "Action":["s3:GetObject","s3:ListBucket","s3:GetBucketLocation"],
 "Resource":["arn:aws:s3:::oraraksha-bucket","arn:aws:s3:::oraraksha-bucket/*"]}]}
JSON
mc admin policy create rustfs ora-readonly /tmp/ora-readonly.json
mc admin user add rustfs ora-minter "$(openssl rand -hex 24)"   # note the secret you set
mc admin policy attach rustfs ora-readonly --user ora-minter
```
Temporary credentials issued through STS are the intersection of this user's policy and the
session policy, so this user must itself be read-only. Rotate the key that was pasted in chat.

## 2. Backend environment (`.env` of the API)
```bash
LICENSE_SIGNING_KEY=$(openssl rand -hex 32)      # keep secret; losing it invalidates all leases
LICENSE_LEASE_HOURS=48
LICENSE_CRED_SECONDS=3600
RUSTFS_ENDPOINT=http://10.10.6.80
RUSTFS_BUCKET=oraraksha-bucket
RUSTFS_STS_ACCESS_KEY=ora-minter
RUSTFS_STS_SECRET_KEY=<secret from step 1>
```
Install the new Python deps (`cryptography`, `boto3` are in `backend/pyproject.toml`).

## 3. Migrate and restart
```bash
cd backend && alembic upgrade head      # applies 0003_licensing
# restart the API process/container
curl http://10.10.6.80/oraraksha/api/license/public-key   # must return {"algorithm":"ed25519",...}
```

## 4. Create a test key
```bash
cd backend && python -m app.cli key create --label dev-test --months 1 --max-analyses 5
```
(or sign in at `/admin/keys` as the admin user). The key is shown once.

## 5. Check reachability from the test PC
```powershell
Invoke-WebRequest http://10.10.6.80/oraraksha/api/license/public-key
```
If the outer Nginx does not route `/oraraksha/api/` to the API on that host, add the route first.
