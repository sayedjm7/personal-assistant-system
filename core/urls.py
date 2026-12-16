from django.urls import path

from . import views

urlpatterns = [
    # Dashboard
    path('', views.dashboard_view, name='dashboard'),

    # Authentication & Profile (FR1 - FR6)
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('profile/', views.profile_view, name='profile'),
    path('profile/change-password/', views.change_password_view, name='change_password'),

    # Appointments (FR7 - FR11)
    path('appointments/', views.appointments_list_view, name='appointments_list'),
    path('appointments/create/', views.appointment_create_view, name='appointment_create'),
    path('appointments/<int:pk>/edit/', views.appointment_edit_view, name='appointment_edit'),
    path('appointments/<int:pk>/delete/', views.appointment_delete_view, name='appointment_delete'),

    # Tasks (FR12 - FR17)
    path('tasks/', views.tasks_list_view, name='tasks_list'),
    path('tasks/create/', views.task_create_view, name='task_create'),
    path('tasks/<int:pk>/edit/', views.task_edit_view, name='task_edit'),
    path('tasks/<int:pk>/status/', views.task_update_status_view, name='task_update_status'),
    path('tasks/<int:pk>/delete/', views.task_delete_view, name='task_delete'),

    # Goals (FR18 - FR22)
    path('goals/', views.goals_list_view, name='goals_list'),
    path('goals/create/', views.goal_create_view, name='goal_create'),
    path('goals/<int:pk>/edit/', views.goal_edit_view, name='goal_edit'),
    path('goals/<int:pk>/progress/', views.goal_update_progress_view, name='goal_update_progress'),
    path('goals/<int:pk>/delete/', views.goal_delete_view, name='goal_delete'),

    # Events & Reminders (FR23 - FR27)
    path('events/', views.events_list_view, name='events_list'),
    path('events/create/', views.event_create_view, name='event_create'),
    path('events/<int:pk>/edit/', views.event_edit_view, name='event_edit'),
    path('events/<int:pk>/delete/', views.event_delete_view, name='event_delete'),
    path(
        'events/<int:pk>/reminders/<int:reminder_pk>/delete/',
        views.event_reminder_delete_view,
        name='event_reminder_delete',
    ),

    # In-App Notifications (FR27, BR5)
    path(
        'notifications/<int:pk>/dismiss/',
        views.notification_dismiss_view,
        name='notification_dismiss',
    ),
    path(
        'notifications/dismiss-all/',
        views.notifications_dismiss_all_view,
        name='notifications_dismiss_all',
    ),

    # Budgets (FR28 - FR31)
    path('budgets/', views.budgets_list_view, name='budgets_list'),
    path('budgets/create/', views.budget_create_view, name='budget_create'),
    path('budgets/<int:pk>/edit/', views.budget_edit_view, name='budget_edit'),
    path('budgets/<int:pk>/delete/', views.budget_delete_view, name='budget_delete'),

    # Expenses (FR32 - FR35)
    path('expenses/', views.expenses_list_view, name='expenses_list'),
    path('expenses/create/', views.expense_create_view, name='expense_create'),
    path('expenses/<int:pk>/edit/', views.expense_edit_view, name='expense_edit'),
    path('expenses/<int:pk>/delete/', views.expense_delete_view, name='expense_delete'),

    # Financial Status Review (UC15, FR36 - FR37)
    path('finance/status/', views.financial_status_view, name='financial_status'),

    # Summaries (FR39 - FR40)
    path('summaries/', views.summaries_view, name='summaries'),
    path('goals/summary/', views.goal_summary_view, name='goal_summary'),
    path('finance/summary/', views.financial_summary_view, name='financial_summary'),
]
