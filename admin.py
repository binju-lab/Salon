from itertools import groupby

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_wtf import FlaskForm
from wtforms import DateField, DateTimeLocalField, HiddenField, IntegerField, SelectField, StringField, SubmitField, TimeField
from wtforms.widgets import DateInput, DateTimeInput, TimeInput
from wtforms.validators import DataRequired, NumberRange
from auth import roles_required
from models import Appointment, Service, StaffService, Unavailability, User, WorkingShift, Workstation
from models import db
from flask_login import current_user

# Role D: Ruizhe Zheng 24107708
# 管理页面后端代码
admin = Blueprint("admin", __name__, url_prefix='/admin')

PAGE_SIZE = 10


def _paginate(items):
    """Slice a list for the list pages. One page of ten by default."""
    if hasattr(items, "all"):
        # The getters hand back a Query; one query is enough for a page of ten.
        items = items.all()
    try:
        page = int(request.args.get("page", 1))
    except (TypeError, ValueError):
        page = 1
    total = len(items)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(page, 1), pages)
    start = (page - 1) * PAGE_SIZE
    return {
        "items": items[start:start + PAGE_SIZE],
        "page": page,
        "pages": pages,
        "total": total,
        "first": start + 1 if total else 0,
        "last": min(start + PAGE_SIZE, total),
    }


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
    pager = _paginate(getServices())
    return render_template('admin/adminServices.html', user=getCurrentAdmin(), services=pager['items'], pager=pager)
@admin.get('/staff-services')
@roles_required("admin")
def staff_services():
    # Paginate whole stylists, never their individual links: a page of links
    # would cut a stylist's services in half and look like missing skills.
    links = getStaffServices().order_by(StaffService.stylist_id, StaffService.service_id).all()
    groups = [
        (stylist_id, list(items))
        for stylist_id, items in groupby(links, key=lambda link: link.stylist_id)
    ]
    pager = _paginate(groups)
    return render_template('admin/adminStaffServices.html', user=getCurrentAdmin(), staff_services=pager['items'], pager=pager)
@admin.get('/workstations')
@roles_required("admin")
def workstations():
    pager = _paginate(getWorkstations())
    return render_template('admin/adminWorkstations.html', user=getCurrentAdmin(), workstations=pager['items'], pager=pager)
@admin.get('/shifts')
@roles_required("admin")
def shifts():
    pager = _paginate(getShifts())
    return render_template('admin/adminShifts.html', user=getCurrentAdmin(), working_shifts=pager['items'], pager=pager)
@admin.get('/unavailability')
@roles_required("admin")
def unavailability():
    pager = _paginate(getUnavailabilities())
    return render_template('admin/adminUnavailability.html', user=getCurrentAdmin(), unavailabilities=pager['items'], pager=pager)
@admin.get('/overview')
@roles_required("admin")
def overview():
    pager = _paginate(getOverview())
    return render_template('admin/adminOverview.html', user=getCurrentAdmin(), appointments=pager['items'], pager=pager)

# service -----------------------------------------------------------------------------------
# service添加跳转
@admin.get('/services/new')
@roles_required("admin")
def addService():
    # newid = db.session.query(db.func.max(Service.id)).scalar()+1
    form = ServiceForm(obj=None)
    form.id.data = nextId(Service)
    return render_template('admin/editService.html',user=getCurrentAdmin(),form=form,op="add")

# service编辑跳转
@admin.get('/services/<id>/edit')
@roles_required("admin")
def editService(id):
    service = db.session.query(Service).get({"id":int(id)})
    form = ServiceForm(obj=service)
    form.id.data = id
    return render_template('admin/editService.html',user=getCurrentAdmin(),form=form,op="edit")

# service表单提交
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
                db.session.commit()
                flash(f'Service "{data.name}" added.', "ok")
                return redirect(url_for('admin.services'), code=303)
            case "edit":
                ser = db.session.query(Service).get({"id":int(id)})
                ser.name = data.name
                ser.description = data.description
                ser.price_minor = data.price_minor
                ser.duration_minutes = data.duration_minutes
                ser.required_workstation_type = data.required_workstation_type
                ser.is_active = data.is_active
                db.session.commit()
                flash(f'Service "{ser.name}" updated.', "ok")
                return redirect(url_for('admin.services'), code=303)
            case _:
                abort(400, description=f"Unknown operation: {op}")
    else:
        return render_template('admin/editService.html',user=getCurrentAdmin(),form=form,op=op)

# service表单 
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
        choices=[('', ''), ('chair', 'Chair'), ('colour', 'Perm & Dye')],
        validators=[DataRequired()],
    )
    submit = SubmitField('submit', render_kw={'class': 'btn btn-primary'})

# service切换
@admin.post('/services/<id>/toggle')
@roles_required("admin")
def toggleService(id):
    service = db.session.query(Service).get({"id":int(id)})
    service.is_active = service.is_active == False
    db.session.commit()
    flash(
        f'Service "{service.name}" {"enabled" if service.is_active else "disabled"}.',
        "ok",
    )

    return jsonify({
        "message": "the service is toggled",
        "redirect_url": "/admin/services"})

# staff-service (add only) -----------------------------------------------------------------------------------
def _available_staff_service_options():
    """Return stylists who still lack at least one service and their missing services."""
    stylists = (
        db.session.query(User)
        .filter(User.role == "stylist")
        .order_by(User.name)
        .all()
    )
    services = db.session.query(Service).order_by(Service.name).all()
    existing_pairs = {
        (row.stylist_id, row.service_id)
        for row in db.session.query(StaffService.stylist_id, StaffService.service_id).all()
    }
    stylist_choices = []
    missing_by_stylist = {}
    for stylist in stylists:
        missing = [
            (str(service.id), service.name)
            for service in services
            if (stylist.id, service.id) not in existing_pairs
        ]
        if missing:
            stylist_choices.append((str(stylist.id), stylist.name))
            missing_by_stylist[str(stylist.id)] = [
                {"id": sid, "name": name} for sid, name in missing
            ]
    return stylist_choices, missing_by_stylist


def _render_add_staff_service(form, op="add", selected_stylist=None):
    stylist_choices, missing_by_stylist = _available_staff_service_options()
    form.stylist_id.choices = stylist_choices
    if stylist_choices:
        if selected_stylist not in missing_by_stylist:
            selected_stylist = stylist_choices[0][0]
        form.stylist_id.data = selected_stylist
        form.service_id.choices = [
            (item["id"], item["name"]) for item in missing_by_stylist[selected_stylist]
        ]
    else:
        form.service_id.choices = []
    return render_template(
        'admin/editStaffService.html',
        user=getCurrentAdmin(),
        form=form,
        op=op,
        missing_by_stylist=missing_by_stylist,
        has_available_pairs=bool(stylist_choices),
    )


# staff-servicet添加跳转
@admin.get('/staff-services/new')
@roles_required("admin")
def addStaffService():
    form = StaffServiceForm(obj=None)
    return _render_add_staff_service(
        form, op="add", selected_stylist=request.args.get("stylist_id")
    )

# staff-service表单提交
@admin.post('/staff-services/<op>')
@roles_required("admin")
def submitStaffService(op):
    print("staff service operation: " + op)
    form = StaffServiceForm()
    form.stylist_id.choices = getStylistOptions()
    form.service_id.choices = getServiceOptions()
    if form.validate_on_submit():
        match op:
            case "add":
                stylist_id = int(form.stylist_id.data)
                service_id = int(form.service_id.data)
                existing = db.session.get(
                    StaffService,
                    {"stylist_id": stylist_id, "service_id": service_id},
                )
                if existing is not None:
                    # The pair is a composite primary key, so say so instead of
                    # letting the INSERT raise an IntegrityError.
                    flash("That stylist already has this service.", "error")
                    return redirect(url_for("admin.addStaffService"))
                db.session.add(
                    StaffService(stylist_id=stylist_id, service_id=service_id)
                )
                db.session.commit()
                stylist = db.session.get(User, stylist_id)
                service = db.session.get(Service, service_id)
                if stylist and service:
                    flash(f'Assigned "{service.name}" to {stylist.name}.', "ok")
                else:
                    flash("Staff skill added.", "ok")
                return redirect(url_for('admin.staff_services'), code=303)
            case _:
                abort(400, description=f"Unknown operation: {op}")
    else:
        return _render_add_staff_service(form, op=op, selected_stylist=form.stylist_id.data)

# staff-service表单
class StaffServiceForm(FlaskForm):
    stylist_id = SelectField('stylist', choices=[('', '')], validators=[DataRequired()])
    service_id = SelectField('service', choices=[('', '')], validators=[DataRequired()])
    submit = SubmitField('submit', render_kw={'class': 'btn btn-primary'})

# staff-service删除
@admin.post('/staff-services/<stylistId>/<serviceId>/delete')
@roles_required("admin")
def deleteStaffService(stylistId,serviceId):
    staffservice = db.session.query(StaffService).get({"stylist_id":int(stylistId),"service_id":int(serviceId)})
    message = "staff-service deletion failed"
    if staffservice:
        db.session.delete(staffservice)
        db.session.commit()
        message = "the staff-service is deleted"
        flash("Staff skill removed.", "ok")

    return jsonify({
        "message": message,
        "redirect_url": "/admin/staff-services"})

# workstation -----------------------------------------------------------------------------------
# workstation添加跳转
@admin.get('/workstations/new')
@roles_required("admin")
def addWorkstation():
    form = WorkstationForm(obj=None)
    form.id.data = nextId(Workstation)
    return render_template('admin/editWorkstation.html', user=getCurrentAdmin(), form=form, op="add")

# workstation编辑跳转
@admin.get('/workstations/<id>/edit')
@roles_required("admin")
def editWorkstation(id):
    workstation = db.session.query(Workstation).get({"id": int(id)})
    form = WorkstationForm(obj=workstation)
    form.id.data = id
    return render_template('admin/editWorkstation.html', user=getCurrentAdmin(), form=form, op="edit")

# workstation表单提交
@admin.post('/workstations/<id>/<op>')
@roles_required("admin")
def submitWorkstation(id, op):
    print("workstation operation: " + op)
    form = WorkstationForm()
    if form.validate_on_submit():
        data = Workstation(
            id=form.id.data,
            label=form.label.data,
            workstation_type=form.workstation_type.data,
            is_active=True)
        match op:
            case "add":
                db.session.add(data)
                db.session.commit()
                flash(f'Workstation "{data.label}" added.', "ok")
                return redirect(url_for('admin.workstations'), code=303)
            case "edit":
                ws = db.session.query(Workstation).get({"id": int(id)})
                ws.label = data.label
                ws.workstation_type = data.workstation_type
                db.session.commit()
                flash(f'Workstation "{ws.label}" updated.', "ok")
                return redirect(url_for('admin.workstations'), code=303)
            case _:
                abort(400, description=f"Unknown operation: {op}")
    else:
        return render_template('admin/editWorkstation.html', user=getCurrentAdmin(), form=form, op=op)

# workstation表单 
class WorkstationForm(FlaskForm):
    id = HiddenField()
    label = StringField('label', validators=[DataRequired()])
    workstation_type = SelectField(
        'workstation_type',
        choices=[('chair', 'Chair'), ('colour', 'Perm & Dye')],
        validators=[DataRequired()],
    )
    submit = SubmitField('submit', render_kw={'class': 'btn btn-primary'})

# workstation切换
@admin.post('/workstations/<id>/toggle')
@roles_required("admin")
def toggleWorkstation(id):
    workstation = db.session.query(Workstation).get({"id":int(id)})
    workstation.is_active = workstation.is_active == False
    db.session.commit()
    flash(
        f'Workstation "{workstation.label}" {"enabled" if workstation.is_active else "disabled"}.',
        "ok",
    )

    return jsonify({
        "message": "the workstation is toggled",
        "redirect_url": "/admin/workstations"})

# working shift -----------------------------------------------------------------------------------
# working shift添加跳转
@admin.get('/shifts/new')
@roles_required("admin")
def addShift():
    form = ShiftForm(obj=None)
    form.id.data = nextId(WorkingShift)
    form.stylist_id.choices = getStylistOptions()
    return render_template('admin/editShift.html', user=getCurrentAdmin(), form=form, op="add")

# working shift编辑跳转
@admin.get('/shifts/<id>/edit')
@roles_required("admin")
def editShift(id):
    shift = db.session.query(WorkingShift).get({"id": int(id)})
    form = ShiftForm(obj=shift)
    form.id.data = id
    form.stylist_id.choices = getStylistOptions()
    return render_template('admin/editShift.html', user=getCurrentAdmin(), form=form, op="edit")

# working shift表单提交
@admin.post('/shifts/<id>/<op>')
@roles_required("admin")
def submitShift(id, op):
    print("shift operation: " + op)
    form = ShiftForm()
    form.stylist_id.choices = getStylistOptions()
    if form.validate_on_submit():
        data = WorkingShift(
            id=form.id.data,
            stylist_id=int(form.stylist_id.data),
            work_date=form.work_date.data,
            start_time=form.start_time.data,
            end_time=form.end_time.data)
        match op:
            case "add":
                db.session.add(data)
                db.session.commit()
                flash("Working shift added.", "ok")
                return redirect(url_for('admin.shifts'), code=303)
            case "edit":
                sh = db.session.query(WorkingShift).get({"id": int(id)})
                sh.stylist_id = data.stylist_id
                sh.work_date = data.work_date
                sh.start_time = data.start_time
                sh.end_time = data.end_time
                db.session.commit()
                flash("Working shift updated.", "ok")
                return redirect(url_for('admin.shifts'), code=303)
            case _:
                abort(400, description=f"Unknown operation: {op}")
    else:
        return render_template('admin/editShift.html', user=getCurrentAdmin(), form=form, op=op)

# working shift表单 
class ShiftForm(FlaskForm):
    id = HiddenField()
    stylist_id = SelectField('stylist', choices=[('', '')], validators=[DataRequired()])
    work_date = DateField(
        'work_date',
        format='%Y-%m-%d',
        validators=[DataRequired()],
        widget=DateInput(),
    )
    start_time = TimeField(
        'start_time',
        format='%H:%M',
        validators=[DataRequired()],
        widget=TimeInput(),
    )
    end_time = TimeField(
        'end_time',
        format='%H:%M',
        validators=[DataRequired()],
        widget=TimeInput(),
    )
    submit = SubmitField('submit', render_kw={'class': 'btn btn-primary'})

# shift删除
@admin.post('/shifts/<id>/delete')
@roles_required("admin")
def deleteShift(id):
    shift = db.session.query(WorkingShift).get({"id":int(id)})
    message = ""
    if shift:
        db.session.delete(shift)
        db.session.commit()
        message = "the shift is deleted"
        flash("Working shift deleted.", "ok")

    return jsonify({
        "message": message,
        "redirect_url": "/admin/shifts"})

# unavailability -----------------------------------------------------------------------------------
# unavailability添加跳转
@admin.get('/unavailability/new')
@roles_required("admin")
def addUnavailability():
    form = UnavailabilityForm(obj=None)
    form.id.data = nextId(Unavailability)
    form.stylist_id.choices = getStylistOptions()
    return render_template('admin/editUnavailability.html', user=getCurrentAdmin(), form=form, op="add")

# unavailability编辑跳转
@admin.get('/unavailability/<id>/edit')
@roles_required("admin")
def editUnavailability(id):
    unavailability = db.session.query(Unavailability).get({"id": int(id)})
    form = UnavailabilityForm(obj=unavailability)
    form.id.data = id
    form.stylist_id.choices = getStylistOptions()
    return render_template('admin/editUnavailability.html', user=getCurrentAdmin(), form=form, op="edit")

# unavailability表单提交
@admin.post('/unavailability/<id>/<op>')
@roles_required("admin")
def submitUnavailability(id, op):
    print("unavailability operation: " + op)
    form = UnavailabilityForm()
    form.stylist_id.choices = getStylistOptions()
    if form.validate_on_submit():
        data = Unavailability(
            id=form.id.data,
            stylist_id=int(form.stylist_id.data),
            starts_at=form.starts_at.data,
            ends_at=form.ends_at.data,
            reason=form.reason.data)
        match op:
            case "add":
                db.session.add(data)
                db.session.commit()
                flash("Unavailability added.", "ok")
                return redirect(url_for('admin.unavailability'), code=303)
            case "edit":
                ua = db.session.query(Unavailability).get({"id": int(id)})
                ua.stylist_id = data.stylist_id
                ua.starts_at = data.starts_at
                ua.ends_at = data.ends_at
                ua.reason = data.reason
                db.session.commit()
                flash("Unavailability updated.", "ok")
                return redirect(url_for('admin.unavailability'), code=303)
            case _:
                abort(400, description=f"Unknown operation: {op}")
    else:
        return render_template('admin/editUnavailability.html', user=getCurrentAdmin(), form=form, op=op)

# unavailability表单
class UnavailabilityForm(FlaskForm):
    id = HiddenField()
    stylist_id = SelectField('stylist', choices=[('', '')], validators=[DataRequired()])
    starts_at = DateTimeLocalField(
        'starts_at',
        format='%Y-%m-%dT%H:%M',
        validators=[DataRequired()],
    )
    ends_at = DateTimeLocalField(
        'ends_at',
        format='%Y-%m-%dT%H:%M',
        validators=[DataRequired()],
    )
    reason = SelectField(
        'reason',
        choices=[('', ''), ('break', 'break'), ('leave', 'leave')],
        validators=[DataRequired()],
    )
    submit = SubmitField('submit', render_kw={'class': 'btn btn-primary'})

# unavailability删除
@admin.post('/unavailability/<id>/delete')
@roles_required("admin")
def deleteUnavailability(id):
    unavailability = db.session.query(Unavailability).get({"id":int(id)})
    message = ""
    if unavailability:
        db.session.delete(unavailability)
        db.session.commit()
        message = "the unavailability is deleted"
        flash("Unavailability deleted.", "ok")

    return jsonify({
        "message": message,
        "redirect_url": "/admin/unavailability"})

# -----------------------------------------------------------------------------------

def getStylistOptions(include_blank=False):
    users = (
        db.session.query(User)
        .filter(User.role == "stylist")
        .order_by(User.name)
        .all()
    )
    options = [(str(u.id), u.name) for u in users]
    return ([("", "")] + options) if include_blank else options

def getServiceOptions(include_blank=False):
    services = db.session.query(Service).order_by(Service.name).all()
    options = [(str(s.id), s.name) for s in services]
    return ([("", "")] + options) if include_blank else options

def nextId(model):
    max_id = db.session.query(db.func.max(model.id)).scalar()
    return (max_id or 0) + 1
