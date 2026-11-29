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

query_date = date.today()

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
        scheduleDay=getAppointments(user,query_date)
    )

@staff.post("/stylist/appointments/<id>/complete")
@roles_required("stylist")
def complete_appointment(id):
    appt = db.session.query(Appointment).get({"id":int(id)})
    if appt is None:
        return jsonify(error="not found"), 404
 
    appt.status = "completed"
    db.session.commit()                         

    return jsonify({
    "id": appt.id,
    "status": appt.status,
    "redirect_url": "/staff/schedule"})

@staff.post("/stylist/appointments/<id>/cancel")
@roles_required("stylist")
def cancel_appointment(id):
    appt = db.session.query(Appointment).get({"id":int(id)})
    if appt is None:
        return jsonify(error="not found"), 404
 
    appt.status = "cancelled"
    db.session.commit()                            

    return jsonify({
    "id": appt.id,
    "status": appt.status,
    "redirect_url": "/staff/schedule"})

@staff.post("/stylist/appointments/<id>/noshow")
@roles_required("stylist")
def noshow_appointment(id):
    appt = db.session.query(Appointment).get({"id":int(id)})
    if appt is None:
        return jsonify(error="not found"), 404
 
    appt.status = "no_show"
    db.session.commit()                            

    return jsonify({
    "id": appt.id,
    "status": appt.status,
    "redirect_url": "/staff/schedule"})


