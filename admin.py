from flask import Blueprint, abort, redirect, render_template, request, url_for
from flask_wtf import FlaskForm
from wtforms import HiddenField, IntegerField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, NumberRange
from auth import roles_required
from models import Appointment, Service, StaffService, Unavailability, User, WorkingShift, Workstation
from models import db
from flask_login import current_user

# Role D: Ruizhe Zheng 24107708
# 管理页面后端代码
admin = Blueprint("admin", __name__, url_prefix='/admin')

def getCurrentAdmin():
    if current_user.is_authenticated:
        return current_user
    else:
        return (
            db.session.query(User)
            .filter_by(role="admin")
            .order_by(User.id)
            .first()
        )
def getServices():
    return db.session.query(Service)
def getStaffServices():
    return db.session.query(StaffService)
def getWorkstations():
    return db.session.query(Workstation)
def getShifts():
    return db.session.query(WorkingShift)
def getUnavailabilities():
    return db.session.query(Unavailability)
def getOverview():
    return db.session.query(Appointment)

# 登录到管理页面，主页 http://127.0.0.1:5000/admin/services

#上方nav导航栏跳转6个页面：
@admin.get('/services')
@roles_required("admin")
def services():
    return render_template('admin/adminServices.html',user=getCurrentAdmin(),services=getServices())
@admin.get('/staff-services')
@roles_required("admin")
def staff_services():
    return render_template('admin/adminStaffServices.html',user=getCurrentAdmin(),staff_services=getStaffServices())
@admin.get('/workstations')
@roles_required("admin")
def workstations():
    return render_template('admin/adminWorkstations.html',user=getCurrentAdmin(),workstations=getWorkstations())
@admin.get('/shifts')
@roles_required("admin")
def shifts():
    return render_template('admin/adminShifts.html',user=getCurrentAdmin(),working_shifts=getShifts())
@admin.get('/unavailability')
@roles_required("admin")
def unavailability():
    return render_template('admin/adminUnavailability.html',user=getCurrentAdmin(),unavailabilities=getUnavailabilities())
@admin.get('/overview')
@roles_required("admin")
def overview():
    return render_template('admin/adminOverview.html',user=getCurrentAdmin(),appointments=getOverview())


@admin.get('/services/new')
@roles_required("admin")
def addService():
    newid = db.session.query(db.func.max(Service.id)).scalar()+1
    form = ServiceForm(obj=None)
    form.id.data = newid
    return render_template('admin/editService.html',user=getCurrentAdmin(),form=form,op="add")

@admin.get('/services/<id>/edit')
@roles_required("admin")
def editService(id):
    service = db.session.query(Service).get({"id":int(id)})
    form = ServiceForm(obj=service)
    form.id.data = id
    return render_template('admin/editService.html',user=getCurrentAdmin(),form=form,op="edit")

@admin.post('/services/<id>/<op>')
@roles_required("admin")
def submitService(id,op):
    print("service operation: "+op)
    form = ServiceForm()
    if form.validate_on_submit():
        data = Service(
        id=form.id.data,
        name=form.name.data,
        description=form.description.data,
        price_minor=form.price_minor.data,
        duration_minutes=form.duration_minutes.data,
        required_workstation_type=form.required_workstation_type.data,
        is_active = True)
        match op:
            case "add":
                db.session.add(data)
                return redirect(url_for('admin.services'))
            case "edit":
                ser = db.session.query(Service).get({"id":int(id)})
                ser.name = data.id
                ser.description = data.name
                ser.price_minor = data.price_minor
                ser.duration_minutes = data.duration_minutes
                ser.required_workstation_type = data.required_workstation_type
                ser.is_active = data.is_active
                db.session.commit()
                return redirect(url_for('admin.services'))
            case _:
                abort(400, description=f"Unknown operation: {op}")
    else:
        return render_template('admin/editService.html',user=getCurrentAdmin(),form=form,op=op)

    

class ServiceForm(FlaskForm):
    id = HiddenField()
    name = StringField('name', validators=[DataRequired()])
    description = StringField('description', validators=[DataRequired()])

    price_minor = IntegerField(
        'price_minor',
        validators=[DataRequired(), NumberRange(min=0)]
    )
    duration_minutes = IntegerField(
        'duration(minutes)',
        validators=[DataRequired(), NumberRange(min=15, max=120)]
    )
    required_workstation_type = SelectField(
        'workstation_type',
        choices=[('', ''), ('chair', 'chair'), ('colour', 'colour')],
        validators=[DataRequired()],
    )
    submit = SubmitField('submit', render_kw={'class': 'btn btn-primary'})



