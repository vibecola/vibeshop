from datetime import datetime

import httpx


# ANSI colors for clearer output
class Colors:
    HEADER = '\033[95m'
    OKBLUE = '\033[94m'
    OKCYAN = '\033[96m'
    OKGREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'

BASE_URL = "http://localhost:8000/api/v1"
# Admin token for registration
ADMIN_TOKEN = "gm2dK2VSUKA63jU3igQ0m2XBu9kbYHsDsDR0uToLbQX9qsc1dipR36Akb6CvHoAO"

def log(message, type="INFO"):
    timestamp = datetime.now().strftime("%H:%M:%S")
    if type == "SUCCESS":
        print(f"{Colors.OKGREEN}[{timestamp}] [УСПЕХ] {message}{Colors.ENDC}")
    elif type == "ERROR":
        print(f"{Colors.FAIL}[{timestamp}] [ОШИБКА] {message}{Colors.ENDC}")
    elif type == "INFO":
        print(f"{Colors.OKBLUE}[{timestamp}] [ИНФО]  {message}{Colors.ENDC}")
    elif type == "WARNING":
        print(f"{Colors.WARNING}[{timestamp}] [ВНИМАНИЕ] {message}{Colors.ENDC}")

async def test_users_flow():
    log("=== Запуск интеграционных тестов API пользователей ===", "HEADER")
    
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=10.0) as client:
        # Check Health
        try:
            health_resp = await client.get("http://localhost:8000/health")
            if health_resp.status_code == 200:
                log("Сервер доступен (здоров)", "SUCCESS")
            else:
                log(f"Ошибка проверки здоровья сервера: {health_resp.status_code}", "WARNING")
        except Exception as e:
             log(f"Не удалось подключиться к серверу: {e}", "FAIL")
             return

        username = "AutoTestUser"
        password = "StrongPassword123!"

        # 1. Register User
        log(f"1. Попытка регистрации пользователя: {username}", "INFO")
        reg_payload = {
            "username": username,
            "password": password,
            "token": ADMIN_TOKEN,
            "user_type": "company"
        }
        
        response = await client.post("/register", json=reg_payload)
        user_id = None
        
        if response.status_code == 201:
            data = response.json()
            user_id = data.get("id")
            log(f"Пользователь успешно зарегистрирован. ID: {user_id}", "SUCCESS")
        elif response.status_code == 409:
            log(f"Пользователь '{username}' уже существует. (409 Conflict)", "WARNING")
            log("Попытка входа...", "INFO")
        else:
            log("Регистрация не удалась!", "ERROR")
            log(f"Статус: {response.status_code}", "ERROR")
            log(f"Ответ: {response.text}", "ERROR")
            
            # Если 500, то сервер (обычно) ничего полезного не возвращает в body, 
            # но мы уже добавили traceback на сервере.
            return

        # 2. Login User
        log("2. Попытка входа...", "INFO")
        login_payload = {
            "username": username,
            "password": password
        }
        response = await client.post("/auth", json=login_payload)
        
        token = None
        if response.status_code == 200:
            data = response.json()
            token = data.get("access_token")
            log("Вход выполнен успешно. JWT токен получен.", "SUCCESS")
        else:
            log("Вход не удался!", "ERROR")
            log(f"Статус: {response.status_code}", "ERROR")
            log(f"Ответ: {response.text}", "ERROR")
            return

        if not token:
            log("Токен отсутствует в ответе, остановка.", "ERROR")
            return
            
        auth_headers = {"Authorization": f"Bearer {token}"}
        
        # 3. Change Username
        log("3. Тест смены имени пользователя...", "INFO")
        new_username = "AutoTestUser_change_name"
        
        response = await client.patch("/me/username", json={"new_username": new_username}, headers=auth_headers)
        
        if response.status_code == 200:
            log(f"Имя пользователя изменено на: {new_username}", "SUCCESS")
        else:
             log("Смена имени не удалась!", "ERROR")
             log(f"Статус: {response.status_code}", "ERROR")
             log(f"Ответ: {response.text}", "ERROR")

        # 4. Cleanup (Optional: needs admin)
        log("4. Попытка очистки (Требуется вход админа)...", "INFO")
        
        admin_user = "JohnBusiness"
        admin_pass = "1hVI7O0{cWmF*JE"
        
        # Try to login as this admin first
        resp = await client.post("/auth", json={"username": admin_user, "password": admin_pass})
        if resp.status_code != 200:
            # Register if not exists
            resp = await client.post("/register", json={
                "username": admin_user, 
                "password": admin_pass, 
                "token": ADMIN_TOKEN, 
                "user_type": "admin"
            })
            if resp.status_code == 201:
                # Login again
                resp = await client.post("/auth", json={"username": admin_user, "password": admin_pass})
        
        if resp.status_code == 200:
            admin_token = resp.json().get("access_token")
            if user_id:
                del_resp = await client.delete(f"/users/{user_id}/hard", headers={"Authorization": f"Bearer {admin_token}"})
                if del_resp.status_code == 200:
                     log(f"Тестовый пользователь {user_id} удален.", "SUCCESS")
                else:
                     log(f"Не удалось удалить пользователя {user_id}: {del_resp.status_code} - {del_resp.text}", "ERROR")
            else:
                log("Пропуск удаления, ID пользователя неизвестен.", "WARNING")
        else:
             log("Не удалось войти как админ для очистки.", "WARNING")

    log("=== Тесты завершены ===", "HEADER")