import asyncio

import users


async def main():
    await users.test_users_flow()

if __name__ == "__main__":
    asyncio.run(main())
