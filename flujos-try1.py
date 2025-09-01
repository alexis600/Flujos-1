from __future__ import print_function
import datetime
import os.path
import time

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# --- CONFIG ---
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/tasks"
]
SPREADSHEET_ID = "1-J6Nh54qHhhx0mlZ5Tk5NVpSnUxlMHu7ZF_8xoWWDvY"
RANGE_NAME = "Hoja 0!B:F"  # Leer columnas B a F

TASKLIST_NAME = "Flujos"  # Lista de tareas

def main():
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                "credentials.json", SCOPES
            )
            creds = flow.run_local_server(port=0)
        with open("token.json", "w") as token:
            token.write(creds.to_json())

    # Construir servicios
    sheets_service = build("sheets", "v4", credentials=creds)
    tasks_service = build("tasks", "v1", credentials=creds)

    # --- Buscar o crear lista "Flujos" ---
    tasklists = tasks_service.tasklists().list(maxResults=100).execute().get('items', [])
    tasklist_id = None
    for tl in tasklists:
        if tl['title'] == TASKLIST_NAME:
            tasklist_id = tl['id']
            break

    if not tasklist_id:
        new_list = {"title": TASKLIST_NAME}
        created_list = tasks_service.tasklists().insert(body=new_list).execute()
        tasklist_id = created_list['id']
        print(f"Lista '{TASKLIST_NAME}' creada con ID: {tasklist_id}")
    else:
        print(f"Lista '{TASKLIST_NAME}' encontrada con ID: {tasklist_id}")

    # Leer fechas y datos de la hoja
    sheet = sheets_service.spreadsheets()
    result = sheet.values().get(spreadsheetId=SPREADSHEET_ID, range=RANGE_NAME).execute()
    values = result.get("values", [])

    today = datetime.datetime.today().date()

    if not values:
        print("No se encontraron datos.")
        return

    # --- Traer tareas existentes para evitar duplicados ---
    existing_tasks = []
    page_token = None
    while True:
        response = tasks_service.tasks().list(tasklist=tasklist_id, pageToken=page_token).execute()
        existing_tasks.extend(response.get('items', []))
        page_token = response.get('nextPageToken')
        if not page_token:
            break

    # Guardar los IDs únicos ya existentes (desde notes)
    existing_ids = set()
    for t in existing_tasks:
        note = t.get("notes", "")
        if note:
            existing_ids.add(note.strip())

    # --- Crear tareas con manejo de cuota ---
    for row in values:
        if len(row) >= 5:  # fecha + E + C + F
            try:
                fecha = datetime.datetime.strptime(row[0], "%d/%m/%y").date()
                if fecha >= today:
                    E, C, F = row[2], row[1], row[3]
                    titulo, concepto, monto = row[1], row[3], row[4]
                    title = f"Pago de {titulo} en concepto de {concepto} por U$S{monto}"

                    # 10 AM hora local (ART UTC-3) → 13:00 UTC
                    due_datetime = datetime.datetime.combine(fecha, datetime.time(13, 0))
                    due_rfc3339 = due_datetime.isoformat() + 'Z'

                    # Generar ID único
                    unique_id = f"{fecha.isoformat()}|{titulo}|{concepto}|{monto}"

                    # Validar duplicado
                    if unique_id in existing_ids:
                        print(f"Tarea ya existe (ID: {unique_id})")
                        continue

                    # Crear tarea con manejo de cuota
                    task_body = {
                        "title": title,
                        "due": due_rfc3339,
                        "notes": unique_id
                    }

                    while True:
                        try:
                            created_task = tasks_service.tasks().insert(
                                tasklist=tasklist_id, body=task_body
                            ).execute()
                            print(f"Tarea creada: {created_task['title']} para {fecha.strftime('%d/%m/%Y 10:00')}")
                            existing_ids.add(unique_id)
                            time.sleep(1)  # espera 1 segundo entre requests para no saturar
                            break
                        except HttpError as e:
                            if e.resp.status == 403 and "quotaExceeded" in str(e):
                                print("⚠️ Cuota excedida. Esperando 10 segundos antes de reintentar...")
                                time.sleep(10)
                            else:
                                raise

            except ValueError:
                pass  # fila no válida

if __name__ == "__main__":
    main()
