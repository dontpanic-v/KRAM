"""CLI for creating user accounts.

    python -m database.create_user
"""

import getpass

from database.connection import get_connection
from services.auth import hash_password


def create_user():
    username = input("Username: ").strip()
    if not username:
        print("Username cannot be empty.")
        return

    password = getpass.getpass("Password: ")
    if len(password) < 8:
        print("Password must be at least 8 characters.")
        return

    confirm = getpass.getpass("Confirm: ")
    if password != confirm:
        print("Passwords do not match.")
        return

    role = input("Role [user]: ").strip() or "user"
    hashed = hash_password(password)

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO users(username, hashed_password, role) VALUES(%s, %s, %s);",
            (username, hashed, role),
        )
        conn.commit()
        cur.close()
        print(f"Created user '{username}' (role: {role})")
    except Exception as e:
        print(f"Error: {e}")
    finally:
        conn.close()


if __name__ == "__main__":
    create_user()
