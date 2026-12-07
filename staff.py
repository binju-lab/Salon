from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user
from datetime import datetime, date, time, timedelta
from models import db

from sqlalchemy import select

from auth import roles_required
from models import Appointment,User

import availability



# Role D: Ruizhe Zheng 24107708
# 员工页面后端代码
staff = Blueprint("staff", __name__, url_prefix='/staff')

# 可以回看几天，以及最多能看到预约窗口的哪一天
LOOKBACK_DAYS = 7
LOOKAHEAD_DAYS = availability.BOOKING_WINDOW_DAYS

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

def _requested_day():
    """查询串里要看的日期，超出允许范围就夹回边界。"""
    today = date.today()
    earliest = today - timedelta(days=LOOKBACK_DAYS)
    latest = today + timedelta(days=LOOKAHEAD_DAYS)
    raw = (request.args.get("date") or "").strip()
    try:
        day = date.fromisoformat(raw) if raw else today
    except ValueError:
        day = today
    return min(max(day, earliest), latest)

# 登录到员工页面，主页 http://127.0.0.1:5000/staff/schedule
@staff.get('/schedule')
@roles_required("stylist")
def stylist_day():
    # user: 当前登录用户
    # day: 正在看的那一天
    # scheduleDay: 包含指定用户当日预约的列表
    user=getUser()
    day = _requested_day()
    today = date.today()
    earliest = today - timedelta(days=LOOKBACK_DAYS)
    latest = today + timedelta(days=LOOKAHEAD_DAYS)
    return render_template(
        'staff/stylistDay.html',
        user=user,
        day=day,
        today=today,
        prev_day=day - timedelta(days=1) if day > earliest else None,
        next_day=day + timedelta(days=1) if day < latest else None,
        scheduleDay=getAppointments(user, day)
    )

def _staff_action(new_status, require_started=True, stamp_arrival=False):
    """员工动作的统一守卫：存在、本人、未处理、已开始。"""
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
    if stamp_arrival:
        if appointment.arrived_at is not None:
            return jsonify(error="that customer has already arrived"), 409
        appointment.arrived_at = datetime.now().replace(second=0, microsecond=0)
    else:
        appointment.status = new_status
    db.session.commit()
    return jsonify({
        "id": appointment.id,
        "status": appointment.status,
        "redirect_url": "/staff/schedule",
    })

@staff.post("/stylist/appointments/<id>/arrive")
@roles_required("stylist")
def arrive_appointment(id):
    # 到店是记录事实，不要求已经开始
    return _staff_action("confirmed", require_started=False, stamp_arrival=True)

@staff.post("/stylist/appointments/<id>/complete")
@roles_required("stylist")
def complete_appointment(id):
    return _staff_action("completed")

@staff.post("/stylist/appointments/<id>/noshow")
@roles_required("stylist")
def noshow_appointment(id):
    return _staff_action("no_show")
