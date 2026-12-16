# Personal Assistant Web Application

## Project Overview

A full-stack Personal Assistant web application built with Django and SQLite for an **Introduction to Software Engineering** course project. It helps users organize their daily schedule, tasks, events, personal goals, and finances in one place, with automatic scheduling conflict detection, in-app reminders, budget alerts, and interactive summaries.

## Key Features

- **User Authentication & Profile Management:** Email-based registration with duplicate-email prevention, hashed password storage, login/logout with cache-control protection (`@never_cache`), profile editing, and password changes requiring current password verification. All user data is strictly isolated per account.
- **Appointments & Tasks with Conflict Detection:** Full CRUD management for appointments and tasks, quick status updates (`To Do` → `In Progress` → `Done`), and warning-based conflict detection for overlapping appointments or tasks due during an appointment, with a **Save Anyway** confirmation workflow.
- **Personal Goals:** Create goals initialized at `0%` (`Active`), update progress from `0%` to `100%`, and automatically transition between `Active` and `Completed` when reaching `100%`.
- **Events & In-App Reminders:** Schedule events with multiple preset (`15 min`, `1 hour`, `1 day`) or custom datetime reminders that trigger in-app notifications once due.
- **Budgets & Expenses:** Track category-specific or overall budgets across custom date periods, record expenses, automatically recalculate total spent and remaining balance, and trigger in-app **Threshold Reached** and **Budget Exceeded** alerts.
- **Dashboard & Summaries:** At-a-glance dashboard showing upcoming 7-day appointments and events, pending tasks, active goals, current budget statuses, and due notifications, along with filterable **Goal Progress** and **Financial Activity** summaries.

## Architecture & Tech Stack

- **Architecture:** Django MVC/MVT combined with a dedicated **Service Layer** (`core/services.py`) separating business logic (`ConflictService`, `NotificationService`, `FinanceService`, `DashboardService`) from views and models, built with OOP principles (inheritance, encapsulation, polymorphism).
- **Backend:** Python 3, Django (`Django>=5.0,<7.0`)
- **Database:** SQLite (`db.sqlite3`)
- **Frontend:** HTML5, pure offline CSS3 (`core/static/core/css/style.css`) with Light/Dark theme switching and zero external CDN dependencies, plus lightweight Vanilla JavaScript
- **Testing:** Django `TestCase` automated test suite (`core/tests.py`)

## Setup & Run

### 1. Clone the Repository

```bash
git clone https://github.com/sayedjm7/personal-assistant-system.git
cd personal-assistant-system
```

### 2. Create and Activate a Virtual Environment

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Apply Database Migrations

```bash
python manage.py migrate
```

### 5. Start the Development Server

```bash
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser (unauthenticated visitors are redirected to `/login/`, and new accounts can be created at `/register/`).

## Running Automated Tests

Run the full automated test suite with:

```bash
python manage.py test
```

For verbose output listing each test case:

```bash
python manage.py test -v 2
```
