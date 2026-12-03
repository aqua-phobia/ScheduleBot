import re

import asyncpg

from app.config import DATABASE_URL

pool: asyncpg.Pool

GROUP_RE = re.compile(r"^\s*(\d+/\d+)\s*[-–—]\s*(.+?)\s*[-–—]\s*(\d+/\d+)\s*$")


def parse_group(name: str) -> tuple[str | None, str, str]:
    m = GROUP_RE.match(name)
    if m:
        return m.group(1), m.group(2), m.group(3)
    return None, "Другое", "—"


def normalize_group_name(name: str) -> str:
    m = GROUP_RE.match(name)
    if m:
        return f"{m.group(1)} - {m.group(2)} - {m.group(3)}"
    return name.strip()


async def init_db():
    global pool
    pool = await asyncpg.create_pool(DATABASE_URL)
    async with pool.acquire() as c:
        await c.execute(
            """
            CREATE TABLE IF NOT EXISTS groups (
                id int PRIMARY KEY,
                name text NOT NULL,
                level text, specialty text NOT NULL, stream text NOT NULL,
                updated_at timestamptz NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS sources (
                id serial PRIMARY KEY,
                group_id int NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
                tg_user_id bigint,
                login text NOT NULL UNIQUE,
                password_enc text NOT NULL,
                ok boolean NOT NULL DEFAULT true,
                last_ok timestamptz
            );
            CREATE TABLE IF NOT EXISTS bindings (
                chat_id bigint PRIMARY KEY,
                group_id int NOT NULL REFERENCES groups(id),
                set_by bigint,
                notify boolean NOT NULL DEFAULT false
            );
            CREATE TABLE IF NOT EXISTS group_schedules (
                group_id int NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
                week_start date NOT NULL,
                hash text NOT NULL,
                data jsonb NOT NULL,
                updated_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (group_id, week_start)
            );
            CREATE TABLE IF NOT EXISTS users (
                user_id bigint PRIMARY KEY,
                first_seen timestamptz NOT NULL DEFAULT now(),
                last_seen timestamptz NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS widget_picks (
                user_id bigint NOT NULL,
                version text NOT NULL,
                picks int NOT NULL DEFAULT 1,
                last_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (user_id, version)
            );
            CREATE TABLE IF NOT EXISTS auto_rate (
                user_id bigint PRIMARY KEY,
                enabled boolean NOT NULL DEFAULT false,
                last_poll timestamptz,
                sent int NOT NULL DEFAULT 0,
                login text
            );
            ALTER TABLE auto_rate ADD COLUMN IF NOT EXISTS login text;
            ALTER TABLE auto_rate ADD COLUMN IF NOT EXISTS dry boolean NOT NULL DEFAULT true;
            -- Боевой режим по умолчанию: один раз переводим старые записи и сам DEFAULT на false.
            -- Условие по текущему DEFAULT делает миграцию одноразовой: потом выбор в /rate не сбрасывается.
            DO $$
            BEGIN
                IF (SELECT column_default FROM information_schema.columns
                    WHERE table_name = 'auto_rate' AND column_name = 'dry') = 'true' THEN
                    UPDATE auto_rate SET dry = false;
                    ALTER TABLE auto_rate ALTER COLUMN dry SET DEFAULT false;
                END IF;
            END $$;
            CREATE TABLE IF NOT EXISTS auto_rate_done (
                user_id bigint NOT NULL,
                item_id text NOT NULL,
                at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (user_id, item_id)
            );
            CREATE TABLE IF NOT EXISTS group_exams (
                group_id int PRIMARY KEY REFERENCES groups(id) ON DELETE CASCADE,
                data jsonb NOT NULL,
                updated_at timestamptz NOT NULL DEFAULT now()
            );
            """
        )
        for r in await c.fetch("SELECT id, name FROM groups"):
            fixed = normalize_group_name(r["name"])
            if fixed != r["name"]:
                await c.execute("UPDATE groups SET name=$1 WHERE id=$2", fixed, r["id"])
        await c.execute(
            """
            INSERT INTO users (user_id) SELECT chat_id FROM bindings WHERE chat_id > 0
            UNION SELECT set_by FROM bindings WHERE set_by IS NOT NULL
            ON CONFLICT DO NOTHING
            """
        )


async def touch_user(user_id: int):
    async with pool.acquire() as c:
        await c.execute(
            """
            INSERT INTO users (user_id) VALUES ($1)
            ON CONFLICT (user_id) DO UPDATE SET last_seen = now()
            """,
            user_id,
        )


async def add_widget_pick(user_id: int, version: str):
    async with pool.acquire() as c:
        await c.execute(
            """
            INSERT INTO widget_picks (user_id, version) VALUES ($1,$2)
            ON CONFLICT (user_id, version) DO UPDATE SET picks = widget_picks.picks + 1, last_at = now()
            """,
            user_id, version,
        )


async def upsert_group(c, gid: int, name: str):
    name = normalize_group_name(name)
    level, spec, stream = parse_group(name)
    await c.execute(
        """
        INSERT INTO groups (id, name, level, specialty, stream) VALUES ($1,$2,$3,$4,$5)
        ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name, level=EXCLUDED.level,
            specialty=EXCLUDED.specialty, stream=EXCLUDED.stream, updated_at=now()
        """,
        gid, name, level, spec, stream,
    )


async def has_source(gid: int) -> bool:
    async with pool.acquire() as c:
        return bool(await c.fetchval("SELECT 1 FROM sources WHERE group_id=$1 AND ok", gid))


async def get_binding(chat_id: int):
    async with pool.acquire() as c:
        return await c.fetchrow("SELECT * FROM bindings WHERE chat_id=$1", chat_id)


async def get_group(gid: int):
    async with pool.acquire() as c:
        return await c.fetchrow("SELECT * FROM groups WHERE id=$1", gid)


async def bind(chat_id: int, gid: int, user_id: int):
    async with pool.acquire() as c:
        await c.execute(
            """
            INSERT INTO bindings (chat_id, group_id, set_by) VALUES ($1,$2,$3)
            ON CONFLICT (chat_id) DO UPDATE SET group_id=EXCLUDED.group_id, set_by=EXCLUDED.set_by
            """,
            chat_id, gid, user_id,
        )


async def all_groups():
    async with pool.acquire() as c:
        return await c.fetch("SELECT * FROM groups")
