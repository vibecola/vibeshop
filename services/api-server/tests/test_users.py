"""
Тесты для users router.
Используем подход с отключенным lifespan для избежания проблем с подключением к БД.
"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Переменные окружения устанавливаются в conftest.py

# Добавляем родительскую директорию в путь для импортов
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Мокаем connect_db ДО импорта приложения
mock_pool = MagicMock()
mock_pool.close = AsyncMock()

# Настраиваем acquire для health check
mock_connection = AsyncMock()
mock_connection.execute.return_value = "1"
mock_acquire = MagicMock()
mock_acquire.__aenter__ = AsyncMock(return_value=mock_connection)
mock_acquire.__aexit__ = AsyncMock(return_value=None)
mock_pool.acquire.return_value = mock_acquire

async def mock_connect_db():
    return mock_pool

# Применяем мок перед импортом app
with patch("app.database.connect_db", mock_connect_db):
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.users import get_session_service
    from app.utils.security import get_current_user

# --- ФИКСТУРЫ ---

mock_redis = MagicMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()
mock_redis.delete = AsyncMock()

mock_session_svc = MagicMock()
mock_session_svc.create_session_pair = AsyncMock(return_value=("acc_token_test", "ref_token_test"))
mock_session_svc.revoke_session = AsyncMock()
mock_session_svc.refresh = AsyncMock(return_value=("new_acc", "new_ref"))


@pytest.fixture
def client():
    """Создаем тестовый клиент с замоканной БД."""
    app.dependency_overrides[get_db_pool] = lambda request=None: mock_pool
    app.dependency_overrides[get_redis] = lambda request=None: mock_redis
    app.dependency_overrides[get_session_service] = lambda: mock_session_svc

    # Патчим connect_db В МОДУЛЕ MAIN, так как он уже импортирован
    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c

    app.dependency_overrides.clear()

async def mock_get_current_user(request=None):
    """Мок для авторизованного пользователя"""
    return {
        "id": 10,
        "username": "test_user",
        "user_type": "specialist",
        "password_hash": "old_hash"
    }

# --- ТЕСТЫ РЕГИСТРАЦИИ ---

@patch("app.services.invite_codes.InviteCodeService.register_with_invite", new_callable=AsyncMock)
@patch("app.routers.users.verify_captcha", new_callable=AsyncMock)
def test_register_success(mock_captcha, mock_register, client):
    """Тест успешной регистрации по инвайт-коду"""
    mock_captcha.return_value = None
    mock_register.return_value = (1, "new_specialist", "specialist", "designer")

    payload = {
        "username": "new_specialist",
        "password": "strongpassword123",
        "invite_code": "VALID-INVITE-CODE",
        "cap_token": "test_cap_token",
    }

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 201
    assert response.json()["id"] == 1

def test_register_wrong_token(client):
    """Тест регистрации с несуществующим инвайт-кодом"""
    from fastapi import HTTPException
    with patch("app.services.invite_codes.InviteCodeService.register_with_invite",
               new_callable=AsyncMock) as mock_register, \
         patch("app.routers.users.verify_captcha", new_callable=AsyncMock):
        mock_register.side_effect = HTTPException(status_code=404, detail="Инвайт-код не существует")
        payload = {
            "username": "newuser",
            "password": "password123",
            "invite_code": "WRONG-CODE",
            "cap_token": "test_cap_token",
        }
        response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 404

@patch("app.services.invite_codes.InviteCodeService.register_with_invite", new_callable=AsyncMock)
@patch("app.routers.users.verify_captcha", new_callable=AsyncMock)
def test_register_unique_username(mock_captcha, mock_register, client):
    """Тест регистрации: уникальное имя"""
    from fastapi import HTTPException
    mock_captcha.return_value = None
    mock_register.side_effect = HTTPException(status_code=409, detail="Пользователь с таким именем уже существует")

    payload = {
        "username": "test_user",
        "password": "password123",
        "invite_code": "VALID-INVITE-CODE",
        "cap_token": "test_cap_token",
    }
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 409

def test_register_validation_short_username(client):
    """Тест валидации: короткое имя (минимум 3 символа)"""
    payload = {
        "username": "ab",
        "password": "password123",
        "invite_code": "VALID-INVITE-CODE",
        "cap_token": "test_cap_token",
    }
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 422

def test_register_validation_short_password(client):
    """Тест валидации: короткий пароль (минимум 8 символов)"""
    payload = {
        "username": "validuser",
        "password": "short",
        "invite_code": "VALID-INVITE-CODE",
        "cap_token": "test_cap_token",
    }
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 422

# --- ТЕСТЫ АУТЕНТИФИКАЦИИ ---

@patch("app.repositories.users.UserRepository.get_by_username_or_email", new_callable=AsyncMock)
@patch("app.utils.security.verify_password")
@patch("app.utils.security.ph")
@patch("app.routers.users.verify_captcha", new_callable=AsyncMock)
def test_login_success(mock_captcha, mock_ph, mock_verify, mock_get_user, client):
    """Тест успешного входа"""
    mock_captcha.return_value = None
    mock_ph.check_needs_rehash.return_value = False
    mock_get_user.return_value = {
        "id": 55,
        "username": "test_user",
        "password_hash": "real_hash_in_db",
        "user_type": "specialist"
    }
    mock_verify.return_value = True

    payload = {"username": "test_user", "password": "mypassword123", "cap_token": "test_cap_token"}
    response = client.post("/api/auth", json=payload)

    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"

@patch("app.repositories.users.UserRepository.get_by_username_or_email", new_callable=AsyncMock)
@patch("app.routers.users.verify_captcha", new_callable=AsyncMock)
def test_login_user_not_found(mock_captcha, mock_get_user, client):
    """Тест входа: пользователь не найден"""
    mock_captcha.return_value = None
    mock_get_user.return_value = None

    payload = {"username": "ghost", "password": "password123", "cap_token": "test_cap_token"}
    response = client.post("/api/auth", json=payload)

    assert response.status_code == 401

@patch("app.repositories.users.UserRepository.get_by_username_or_email", new_callable=AsyncMock)
@patch("app.utils.security.verify_password")
@patch("app.utils.security.ph")
@patch("app.routers.users.verify_captcha", new_callable=AsyncMock)
def test_login_wrong_password(mock_captcha, mock_ph, mock_verify, mock_get_user, client):
    """Тест входа: неверный пароль"""
    mock_captcha.return_value = None
    mock_ph.check_needs_rehash.return_value = False
    mock_get_user.return_value = {
        "id": 55,
        "username": "test_user",
        "password_hash": "real_hash_in_db",
        "user_type": "specialist"
    }
    mock_verify.return_value = False

    payload = {"username": "test_user", "password": "wrongpassword", "cap_token": "test_cap_token"}
    response = client.post("/api/auth", json=payload)

    assert response.status_code == 401

def test_login_validation_invalid_characters(client):
    """Тест валидации: недопустимые символы"""
    payload = {"username": "user@name", "password": "password123"}
    response = client.post("/api/auth", json=payload)
    assert response.status_code == 422

# --- ТЕСТЫ ИЗМЕНЕНИЯ ПАРОЛЯ ---

@patch("app.repositories.users.UserRepository.update_password", new_callable=AsyncMock)
@patch("app.repositories.users.UserRepository.get_by_id", new_callable=AsyncMock)
@patch("app.utils.security.verify_password")
@patch("app.utils.security.hash_password")
def test_change_password_success(mock_hash, mock_verify, mock_get_user, mock_update_pwd, client):
    """Тест успешного изменения пароля"""
    app.dependency_overrides[get_current_user] = mock_get_current_user
    
    mock_get_user.return_value = {
        "id": 10,
        "username": "test_user",
        "password_hash": "old_hash",
        "user_type": "specialist"
    }
    mock_verify.return_value = True
    mock_hash.return_value = "new_hashed_password"
    
    payload = {
        "old_password": "old_pass123",
        "new_password": "new_super_pass123"
    }
    
    response = client.patch("/api/users/me/password", json=payload)
    
    assert response.status_code == 200
    assert response.json()["status"] == "success"
    
    del app.dependency_overrides[get_current_user]

@patch("app.repositories.users.UserRepository.get_by_id", new_callable=AsyncMock)
@patch("app.utils.security.verify_password")
def test_change_password_wrong_old(mock_verify, mock_get_user, client):
    """Тест изменения пароля: неверный старый пароль"""
    app.dependency_overrides[get_current_user] = mock_get_current_user
    
    mock_get_user.return_value = {
        "id": 10,
        "username": "test_user",
        "password_hash": "old_hash",
        "user_type": "specialist"
    }
    mock_verify.return_value = False
    
    payload = {
        "old_password": "wrong_old",
        "new_password": "new_pass123"
    }
    
    response = client.patch("/api/users/me/password", json=payload)
    
    assert response.status_code == 401
    
    del app.dependency_overrides[get_current_user]

def test_change_password_unauthorized(client):
    """Тест изменения пароля без авторизации"""
    payload = {
        "old_password": "old_pass123",
        "new_password": "new_pass123"
    }
    response = client.patch("/api/users/me/password", json=payload)
    assert response.status_code in [401, 403]

# --- ТЕСТЫ ПОЛНОГО УДАЛЕНИЯ (HARD DELETE) ---

@patch("app.services.account_purge.AccountPurgeService.purge_account", new_callable=AsyncMock)
@patch("app.repositories.users.UserRepository.get_by_id", new_callable=AsyncMock)
def test_delete_user_hard_success(mock_get_user, mock_purge, client):
    """Тест полного удаления пользователя (админом).

    Админское удаление идёт тем же путём, что и зачистка по истечении грейса:
    голый DELETE на компании падал бы FK-нарушением и отвечал 500.
    """
    user_id_to_delete = 20
    mock_purge.return_value = "deleted"
    mock_pool.fetchval = AsyncMock(return_value=None)

    # 1. Админ авторизован
    async def override_user(request=None):
        return {"id": 1, "user_type": "admin"}

    app.dependency_overrides[get_current_user] = override_user

    # 2. Пользователь существует и не админ
    mock_get_user.return_value = {"id": user_id_to_delete, "user_type": "company"}

    # 3. Вызов эндпоинта
    admin_token = os.getenv('ADMIN_TOKEN')
    response = client.delete(f"/api/users/{user_id_to_delete}/hard", headers={"X-Admin-Token": admin_token})

    assert response.status_code == 200
    assert response.json()["status"] == "success"
    mock_purge.assert_awaited_once()
    
    del app.dependency_overrides[get_current_user]

def test_delete_user_hard_wrong_token(client):
    """Тест полного удаления: неверный токен админа"""
    async def override_user(request=None):
        return {"id": 1, "user_type": "admin"}

    app.dependency_overrides[get_current_user] = override_user

    response = client.delete("/api/users/20/hard", headers={"X-Admin-Token": "WRONG_TOKEN"})
    
    assert response.status_code == 403
    
    del app.dependency_overrides[get_current_user]

@patch("app.repositories.users.UserRepository.get_by_id", new_callable=AsyncMock)
def test_delete_user_hard_target_admin(mock_get_user, client):
    """Тест полного удаления: нельзя удалить админа"""
    async def override_user(request=None):
        return {"id": 1, "user_type": "admin"}

    app.dependency_overrides[get_current_user] = override_user

    mock_get_user.return_value = {"id": 99, "user_type": "admin"}

    admin_token = os.getenv('ADMIN_TOKEN')
    response = client.delete("/api/users/99/hard", headers={"X-Admin-Token": admin_token})
    
    assert response.status_code == 403
    
    del app.dependency_overrides[get_current_user]

# --- HEALTH CHECK ---

def test_health_check(client):
    """Тест эндпоинта здоровья"""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
