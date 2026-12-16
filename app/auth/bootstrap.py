from getpass import getpass

from . import repository, service


def main() -> None:
    """Запрашивает пароль дважды и создаёт первого администратора в пустой базе учётных записей."""
    password = getpass("Пароль первого администратора (12–128 символов): ")
    if not 12 <= len(password) <= 128 or password != getpass("Повторите пароль: "):
        raise SystemExit("Проверьте длину и совпадение паролей")
    if not repository.bootstrap(service.hasher.hash(password)):
        raise SystemExit("Учётные записи уже существуют")
    print("Создан пользователь admin")


if __name__ == "__main__":
    main()
