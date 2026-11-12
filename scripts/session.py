"""Use the documented sample account for explicitly invoked live demo checks."""

from backend.app.auth import COOKIE, DEMO_EMAIL, DEMO_PASSWORD


async def demo_login(client):
    response = await client.post('/api/auth/login', json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
    response.raise_for_status()
    return client.cookies.get(COOKIE)
