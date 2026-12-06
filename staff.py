from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user
from datetime import datetime, date, time, timedelta
from models import db

from sqlalchemy import select

from auth import roles_required
from models import Appointment,User



# Role D: Ruizhe Zheng 24107708
# 员工页面后端代码
staff = Blueprint("staff", __name__, url_prefix='/staff')

def getUser():
    if current_user.is_authenticated:
        return current_user
    else:
        return (
            db.session.query(User)
            .filter_by(role="stylist")
            .order_by(User.id)
            .first()
        )
def _user_id(stylist):
    return stylist.id if isinstance(stylist, User) else stylist
def getAppointments(stylist, date):
    day = date.date() if isinstance(date, datetime) else date
    day_start = datetime.combine(day, time.min)
    day_end = day_start + timedelta(days=1)
    return (
        db.session.query(Appointment)
        .filter(Appointment.stylist_id == _user_id(stylist))
        .filter(Appointment.starts_at >= day_start)
        .filter(Appointment.starts_at < day_end)
        .order_by(Appointment.starts_at)
        .all()
    )

# 登录到员工页面，主页 http://127.0.0.1:5000/staff/schedule
@staff.get('/schedule')
@roles_required("stylist")
def stylist_day():
    # user: 当前登录用户
    # scheduleDay: 包含指定用户当日预约的列表
    user=getUser()
    return render_template(
        'staff/stylistDay.html',
        user=user,
        scheduleDay=getAppointments(user, date.today())
    )

def _staff_action(action, new_status, require_started=True):
    """Apply one staff action with the checks the specification asks for."""
    appointment_id = int(request.view_args["id"])
    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        return jsonify(error="not found"), 404
    if appointment.stylist_id != current_user.id:
        return jsonify(error="that appointment belongs to another stylist"), 403
    if appointment.status != "confirmed":
        return jsonify(error="only a confirmed appointment can be changed"), 409
    if require_started and datetime.now() < appointment.starts_at:
        return jsonify(error="that appointment has not started yet"), 409
    appointment.status = new_status
    db.session.commit()
    return jsonify({
        "id": appointment.id,
        "status": appointment.status,
        "redirect_url": "/staff/schedule",
    })


@staff.post("/stylist/appointments/<id>/complete")
@roles_required("stylist")
def complete_appointment(id):
    return _staff_action("complete", "completed")


@staff.post("/stylist/appointments/<id>/noshow")
@roles_required("stylist")
def noshow_appointment(id):
    return _staff_action("noshow", "no_show")
