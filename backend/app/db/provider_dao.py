import json
import os
import sys
from app.db.models.providers import Provider
from app.utils.logger import get_logger
from app.db.engine import get_engine, Base, get_db

logger = get_logger(__name__)


def get_builtin_providers_path():
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(__file__)
    return os.path.join(base_path, 'builtin_providers.json')


def seed_default_providers():
    """写入内置供应商。

    - 空库：全部写入。
    - 已有数据：只补「内置清单里新增、库里还没有」的供应商，**不覆盖**用户改过的
      任何字段（老库升级后也能拿到新平台）。
    - 顺带修复历史坏数据：内置 Claude 的 base_url 曾被写成裸 "https://"，
      只在仍是这个占位值时修正为官方 OpenAI 兼容地址，用户手改过的不动。
    """
    db = next(get_db())
    try:
        json_path = get_builtin_providers_path()
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                providers = json.load(f)
        except Exception as e:
            logger.error(f"Failed to read builtin_providers.json: {e}")
            return

        existing = {p.id: p for p in db.query(Provider).all()}
        added, repaired = 0, 0

        for p in providers:
            row = existing.get(p['id'])
            if row is None:
                db.add(Provider(
                    id=p['id'],
                    name=p['name'],
                    api_key=p['api_key'],
                    base_url=p['base_url'],
                    logo=p['logo'],
                    type=p['type'],
                    enabled=p.get('enabled', 1)
                ))
                added += 1
                continue
            # 历史坏数据：只认那个明确的占位值，避免覆盖用户自己填的地址
            if (row.base_url or '').strip().rstrip('/') == 'https:' and p['base_url'].strip().rstrip('/') != 'https:':
                logger.warning(
                    "修复内置供应商 %s 的坏 base_url：%r -> %r",
                    row.id, row.base_url, p['base_url'],
                )
                row.base_url = p['base_url']
                repaired += 1

        if added or repaired:
            db.commit()
            logger.info("Default providers synced: added=%d, repaired=%d", added, repaired)
        else:
            logger.info("Providers already up to date, nothing to seed.")
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to seed default providers: {e}")
    finally:
        db.close()


def insert_provider(id: str, name: str, api_key: str, base_url: str, logo: str, type_: str, enabled: int = 1):
    db = next(get_db())
    try:
        provider = Provider(id=id, name=name, api_key=api_key, base_url=base_url, logo=logo, type=type_, enabled=enabled)
        db.add(provider)
        db.commit()
        logger.info(f"Provider inserted successfully. id: {id}, name: {name}, type: {type_}")
        return id
    except Exception as e:
        logger.error(f"Failed to insert provider: {e}")
    finally:
        db.close()


def get_enabled_providers():
    db = next(get_db())
    try:
        return db.query(Provider).filter_by(enabled=1).all()
    finally:
        db.close()


def get_provider_by_name(name: str):
    db = next(get_db())
    try:
        return db.query(Provider).filter_by(name=name).first()
    finally:
        db.close()


def get_provider_by_id(id: str):
    db = next(get_db())
    try:
        return db.query(Provider).filter_by(id=id).first()
    finally:
        db.close()


def get_all_providers():
    db = next(get_db())
    try:
        return db.query(Provider).all()
    finally:
        db.close()


def update_provider(id: str, **kwargs):
    db = next(get_db())
    try:
        provider = db.query(Provider).filter_by(id=id).first()
        if not provider:
            logger.warning(f"Provider {id} not found for update.")
            return

        for key, value in kwargs.items():
            if hasattr(provider, key):
                setattr(provider, key, value)

        db.commit()
        logger.info(f"Provider updated successfully. id: {id}, updated_fields: {list(kwargs.keys())}")
    except Exception as e:
        logger.error(f"Failed to update provider: {e}")
    finally:
        db.close()


def delete_provider(id: str):
    db = next(get_db())
    try:
        provider = db.query(Provider).filter_by(id=id).first()
        if provider:
            db.delete(provider)
            db.commit()
            logger.info(f"Provider deleted successfully. id: {id}")
    except Exception as e:
        logger.error(f"Failed to delete provider: {e}")
    finally:
        db.close()