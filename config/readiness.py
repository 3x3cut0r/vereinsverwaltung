"""Check the internal HTTP listener and PostgreSQL without exposing a probe endpoint."""

from http.client import HTTPConnection

from config import settings


def main() -> None:
    import psycopg

    db = settings.DATABASES["default"]
    with psycopg.connect(
        dbname=db["NAME"],
        user=db["USER"],
        password=db["PASSWORD"],
        host=db["HOST"],
        port=db["PORT"],
        connect_timeout=2,
    ) as connection:
        connection.execute("SELECT 1")

    # A direct HTTP request bypasses the future TLS proxy and must not serve content.
    client = HTTPConnection("127.0.0.1", 8000, timeout=2)
    try:
        client.request("HEAD", "/", headers={"Host": settings.HOST})
        response = client.getresponse()
        if response.status != 301 or response.getheader("Location") != f"https://{settings.HOST}/":
            raise SystemExit("Missing HTTPS redirect")
    finally:
        client.close()


if __name__ == "__main__":
    main()
