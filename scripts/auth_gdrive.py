import argparse
import sys
from webbrowser import Error as BrowserError

from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from oauthlib.oauth2 import OAuth2Error

from app.catalog import CATEGORY_FOLDERS
from app.config import get_settings
from app.services.storage.base import StorageError, StorageNotFound
from app.services.storage.gdrive import (
    DRIVE_SCOPES,
    drive_client,
    drive_errors,
    existing_category_folders,
    root_folder,
    save_token,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Autoriza e verifica o acesso local ao Google Drive.")
    parser.add_argument("--no-browser", action="store_true", help="Mostra o link para abrir no navegador manualmente.")
    args = parser.parse_args()
    settings = get_settings()
    if not settings.gdrive_credentials_path.is_file():
        print(f"Coloque o JSON do cliente OAuth (Aplicativo para computador) em {settings.gdrive_credentials_path}.", file=sys.stderr)
        return 1

    try:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(settings.gdrive_credentials_path), DRIVE_SCOPES, autogenerate_code_verifier=True
        )
        if flow.client_type != "installed":
            raise StorageError("O cliente OAuth deve ser do tipo Aplicativo para computador.")
        print("Aguardando autorização OAuth2 no navegador (até 180 segundos).", flush=True)
        credentials = flow.run_local_server(
            port=0,
            open_browser=not args.no_browser,
            authorization_prompt_message="Abra este link no navegador: {url}" if args.no_browser else None,
            success_message="Autorização recebida. Volte ao terminal para ver a validação do AcervoLegal.",
            timeout_seconds=180,
            access_type="offline",
            prompt="consent",
        )
        if not credentials.refresh_token:
            raise StorageError("O Google não retornou um refresh_token. Autorize novamente com acesso offline.")
        with drive_errors(), drive_client(credentials) as service:
            root = root_folder(service, settings)
            folders = existing_category_folders(service, root["id"])
        save_token(settings.gdrive_token_path, credentials)
    except StorageNotFound:
        print(
            "O Drive retornou 404. Confira GDRIVE_ROOT_FOLDER_ID com o trecho após /folders/ "
            "no URL da pasta e abra o link com a mesma conta usada no consentimento.",
            file=sys.stderr,
        )
        return 1
    except StorageError as error:
        print(error, file=sys.stderr)
        return 1
    except (OAuth2Error, OSError, ValueError, WSGITimeoutError, BrowserError) as error:
        print(f"Autorização não concluída ({type(error).__name__}). Confira a conta, o cliente OAuth e o navegador.", file=sys.stderr)
        return 1

    print(f"Token salvo em {settings.gdrive_token_path}. Pasta acessível: {root['name']}.")
    missing = [name for name in CATEGORY_FOLDERS.values() if name not in folders]
    for name in CATEGORY_FOLDERS.values():
        print(f"  {'OK' if name in folders else 'FALTA'}  {name}")
    if missing:
        print("O driver pode criar as subpastas faltantes no primeiro upload ou sync.", file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
