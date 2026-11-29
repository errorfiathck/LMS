# Academy LMS

A Persian-language staff training and operations portal for Mr. Mahmoudi Academy. It manages learning paths, quizzes, staff records, attendance, and payroll.

The backend uses Django and Django REST Framework. The frontend uses React, TypeScript, and Vite. Local development uses SQLite, and deployments can use PostgreSQL.

## Run locally

Use Python 3.13, Node.js 24, and npm.

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
python manage.py migrate
python manage.py createsuperuser
OTP_MODE=development python manage.py runserver
```

Open [localhost:8000](http://127.0.0.1:8000/). Create the administrator with a phone number in E.164 format. Development OTP mode is for local testing only. See [.env.example](.env.example) for environment settings.

For frontend development with hot reload, run `npm --prefix frontend run dev` in a second terminal. Vite forwards API requests to Django on port 8000.

## Run backend tests

```sh
python manage.py test
```
