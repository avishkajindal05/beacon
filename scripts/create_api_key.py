"""
Bootstrap/ops utility: provision an org-scoped API key directly against
the database. Needed for the first infra_admin key (the API's own
provisioning endpoint requires an existing infra_admin key — deliberate
chicken-and-egg; this script is the egg).

Usage:
    PYTHONPATH=src python scripts/create_api_key.py --org my-observatory --role infra_admin
"""
from __future__ import annotations

import argparse

from beacon.api.auth import create_api_key
from beacon.storage.db import get_engine, get_session, init_db


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", required=True, help="Organization name the key is scoped to")
    parser.add_argument("--role", choices=["ops_user", "infra_admin"], default="ops_user")
    parser.add_argument("--database-url", default=None, help="Override DATABASE_URL")
    args = parser.parse_args()

    engine = get_engine(args.database_url)
    init_db(engine)
    with get_session(engine) as session:
        raw = create_api_key(session, org_name=args.org, role=args.role)

    print(f"org:  {args.org}")
    print(f"role: {args.role}")
    print(f"key:  {raw}")
    print("Store this key now — only its hash is kept server-side.")


if __name__ == "__main__":
    main()
