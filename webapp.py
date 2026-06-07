import os
import sys
import base64
from datetime import datetime, date
from functools import wraps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, send_file, session, jsonify, abort
)

from app.database import SessionLocal, init_db
from app.models import (
    Asset, AssetCategory, Department, Employee, StorageLocation,
    Requisition, ScrapApplication, DepreciationRecord, InventoryTask
)
from app.utils import ensure_directories, get_logger, format_amount
from app.asset_query import AssetQueryService
from app.requisition_transfer import RequisitionService
from app.scrap import ScrapService
from app.depreciation import DepreciationService
from app.operation_log import OperationLogService

logger = get_logger('webapp')

ensure_directories()
init_db()

app = Flask(__name__,
            template_folder=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates'),
            static_folder=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static'))
app.secret_key = 'asset-management-secret-key-2026'
app.config['JSON_AS_ASCII'] = False

DEFAULT_USER_ID = None
DEFAULT_USER_NAME = '系统用户'
DEFAULT_ROLE = 'admin'


def get_db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user():
    db = next(get_db_session())
    try:
        user_id = session.get('user_id') or request.args.get('user_id')
        if user_id:
            user = db.query(Employee).filter(Employee.id == user_id).first()
            if user:
                return user
        admin = db.query(Employee).filter(Employee.role == 'admin').first()
        if admin:
            return admin
        return db.query(Employee).first()
    finally:
        db.close()


@app.context_processor
def inject_globals():
    user = get_current_user()
    return {
        'current_user': user,
        'current_year': date.today().year,
        'now': datetime.now(),
        'os': os,
        'base64': base64
    }


@app.template_filter('fmt_date')
def fmt_date(value):
    if not value:
        return '-'
    if isinstance(value, (datetime, date)):
        return value.strftime('%Y-%m-%d')
    return str(value)[:10]


@app.template_filter('fmt_datetime')
def fmt_datetime(value):
    if not value:
        return '-'
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M')
    return str(value)[:16]


@app.template_filter('fmt_amount')
def fmt_amount(value):
    return format_amount(value)


STATUS_LABELS = {
    'in_stock': ('在库', 'secondary'),
    'in_use': ('在用', 'primary'),
    'idle': ('闲置', 'warning'),
    'scrapping': ('报废中', 'info'),
    'scrapped': ('已报废', 'danger'),
    'transferred': ('转移中', 'dark'),
}


@app.template_filter('status_badge')
def status_badge(status):
    label, cls = STATUS_LABELS.get(status, (status, 'secondary'))
    return f'<span class="badge bg-{cls}">{label}</span>'


@app.route('/')
def index():
    return redirect(url_for('dashboard'))


@app.route('/dashboard')
def dashboard():
    db = next(get_db_session())
    try:
        stats = AssetQueryService.get_asset_statistics(db=db)

        total_value = 0.0
        total_net_value = 0.0
        active_assets = db.query(Asset).filter(Asset.status != 'scrapped').all()
        for a in active_assets:
            total_value += a.purchase_price
            latest_dep = db.query(DepreciationRecord).filter(
                DepreciationRecord.asset_id == a.id
            ).order_by(DepreciationRecord.depreciation_date.desc()).first()
            if latest_dep:
                total_net_value += latest_dep.net_value
            else:
                total_net_value += a.purchase_price
        total_depreciation = round(total_value - total_net_value, 2)

        category_stats = []
        categories = db.query(AssetCategory).all()
        for cat in categories:
            cat_assets = db.query(Asset).filter(
                Asset.category_id == cat.id,
                Asset.status != 'scrapped'
            ).all()
            total = len(cat_assets)
            if total > 0:
                in_use = sum(1 for a in cat_assets if a.status == 'in_use')
                category_stats.append({
                    'name': cat.category_name,
                    'total': total,
                    'in_use': in_use,
                    'utilization': round(in_use / total * 100, 1)
                })
        category_stats.sort(key=lambda x: x['total'], reverse=True)

        recent_assets = db.query(Asset).order_by(Asset.created_at.desc()).limit(5).all()

        return render_template('dashboard.html',
                               stats=stats,
                               total_value=total_value,
                               total_net_value=total_net_value,
                               total_depreciation=total_depreciation,
                               category_stats=category_stats,
                               recent_assets=recent_assets)
    finally:
        db.close()


@app.route('/assets')
def assets():
    db = next(get_db_session())
    try:
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('page_size', 20))

        params = {
            'asset_code': request.args.get('asset_code', '').strip() or None,
            'asset_name': request.args.get('asset_name', '').strip() or None,
            'category_code': request.args.get('category_code', '').strip() or None,
            'status': request.args.get('status', '').strip() or None,
            'location_name': request.args.get('location_name', '').strip() or None,
            'department_name': request.args.get('department_name', '').strip() or None,
            'user_name': request.args.get('user_name', '').strip() or None,
            'page': page,
            'page_size': page_size,
        }

        purchase_start = request.args.get('purchase_start', '').strip()
        purchase_end = request.args.get('purchase_end', '').strip()
        if purchase_start:
            params['purchase_start_date'] = datetime.strptime(purchase_start, '%Y-%m-%d').date()
        if purchase_end:
            params['purchase_end_date'] = datetime.strptime(purchase_end, '%Y-%m-%d').date()

        result = AssetQueryService.query_assets(**params, db=db)

        categories = db.query(AssetCategory).order_by(AssetCategory.category_name).all()

        return render_template('assets.html',
                               result=result,
                               params=request.args,
                               categories=categories,
                               status_options=STATUS_LABELS)
    finally:
        db.close()


@app.route('/assets/export', methods=['GET', 'POST'])
def assets_export():
    if request.method == 'POST':
        data = request.form
    else:
        data = request.args

    params = {
        'asset_code': (data.get('asset_code') or '').strip() or None,
        'asset_name': (data.get('asset_name') or '').strip() or None,
        'category_code': (data.get('category_code') or '').strip() or None,
        'status': (data.get('status') or '').strip() or None,
        'location_name': (data.get('location_name') or '').strip() or None,
        'department_name': (data.get('department_name') or '').strip() or None,
        'user_name': (data.get('user_name') or '').strip() or None,
    }
    purchase_start = (data.get('purchase_start') or '').strip()
    purchase_end = (data.get('purchase_end') or '').strip()
    if purchase_start:
        try:
            params['purchase_start_date'] = datetime.strptime(purchase_start, '%Y-%m-%d').date()
        except:
            pass
    if purchase_end:
        try:
            params['purchase_end_date'] = datetime.strptime(purchase_end, '%Y-%m-%d').date()
        except:
            pass

    export_path = AssetQueryService.batch_export_assets(**params)
    if export_path and os.path.exists(export_path):
        return send_file(export_path, as_attachment=True,
                         download_name=os.path.basename(export_path))
    flash('导出失败或无数据', 'danger')
    return redirect(request.referrer or url_for('assets'))


@app.route('/assets/<asset_id>')
def asset_detail(asset_id):
    db = next(get_db_session())
    try:
        asset = db.query(Asset).filter(Asset.id == asset_id).first()
        if not asset:
            abort(404)
        dep_history = db.query(DepreciationRecord).filter(
            DepreciationRecord.asset_id == asset_id
        ).order_by(DepreciationRecord.depreciation_date.desc()).limit(12).all()
        logs = OperationLogService.query_logs(
            asset_id=asset_id, page=1, page_size=20, db=db
        )
        return render_template('asset_detail.html',
                               asset=asset,
                               dep_history=dep_history,
                               logs=logs.get('logs', []))
    finally:
        db.close()


@app.route('/requisitions')
def requisitions():
    db = next(get_db_session())
    try:
        user = get_current_user()
        status_filter = request.args.get('status', 'pending')

        query = db.query(Requisition)
        if status_filter == 'all':
            pass
        else:
            query = query.filter(Requisition.status == status_filter)

        requisitions_list = query.order_by(Requisition.created_at.desc()).limit(100).all()

        for r in requisitions_list:
            r._asset = db.query(Asset).filter(Asset.id == r.asset_id).first()
            r._applicant = db.query(Employee).filter(Employee.id == r.applicant_id).first()
            r._reviewer = db.query(Employee).filter(Employee.id == r.reviewer_id).first() if r.reviewer_id else None

        counts = {
            'pending': db.query(Requisition).filter(Requisition.status == 'pending').count(),
            'approved': db.query(Requisition).filter(Requisition.status == 'approved').count(),
            'rejected': db.query(Requisition).filter(Requisition.status == 'rejected').count(),
            'returned': db.query(Requisition).filter(Requisition.status == 'returned').count(),
        }

        can_approve = user and user.role in ('admin', 'asset_manager', 'dept_manager')

        return render_template('requisitions.html',
                               requisitions=requisitions_list,
                               counts=counts,
                               status_filter=status_filter,
                               can_approve=can_approve,
                               current_user=user)
    finally:
        db.close()


@app.route('/requisitions/<req_id>/review', methods=['POST'])
def requisition_review(req_id):
    db = next(get_db_session())
    try:
        user = get_current_user()
        action = request.form.get('action')
        comment = request.form.get('comment', '')

        approved = (action == 'approve')
        reviewer_id = user.id if user else None

        result = RequisitionService.review_requisition(
            requisition_id=req_id,
            reviewer_id=reviewer_id,
            approved=approved,
            comment=comment
        )

        if result.get('success'):
            flash(f'领用申请已{"通过" if approved else "拒绝"}', 'success')
        else:
            flash(f'操作失败：{result.get("error", "未知错误")}', 'danger')

        return redirect(url_for('requisitions'))
    finally:
        db.close()


@app.route('/scraps')
def scraps():
    db = next(get_db_session())
    try:
        user = get_current_user()
        current_role = user.role if user else 'admin'

        stage = request.args.get('stage', 'my')

        my_pending = []
        all_pending_admin = []
        all_pending_dept = []
        all_pending_finance = []

        admin_q = db.query(ScrapApplication).filter(ScrapApplication.status == 'pending_admin')
        dept_q = db.query(ScrapApplication).filter(ScrapApplication.status == 'pending_dept')
        finance_q = db.query(ScrapApplication).filter(ScrapApplication.status == 'pending_finance')

        all_pending_admin = admin_q.order_by(ScrapApplication.created_at.desc()).all()
        all_pending_dept = dept_q.order_by(ScrapApplication.created_at.desc()).all()
        all_pending_finance = finance_q.order_by(ScrapApplication.created_at.desc()).all()

        for app_list in [all_pending_admin, all_pending_dept, all_pending_finance]:
            for app in app_list:
                app._asset = db.query(Asset).filter(Asset.id == app.asset_id).first()
                app._applicant = db.query(Employee).filter(Employee.id == app.applicant_id).first()

        counts = {
            'pending_admin': len(all_pending_admin),
            'pending_dept': len(all_pending_dept),
            'pending_finance': len(all_pending_finance),
        }

        my_pending = []
        if current_role in ('admin', 'asset_manager'):
            my_pending = all_pending_admin
        elif current_role == 'dept_manager':
            if user and user.department_id:
                my_pending = [app for app in all_pending_dept
                              if app._asset and app._asset.department_id == user.department_id]
        elif current_role == 'finance':
            my_pending = all_pending_finance

        display_list = my_pending if stage == 'my' else {
            'admin': all_pending_admin,
            'dept': all_pending_dept,
            'finance': all_pending_finance,
        }.get(stage, [])

        can_approve_admin = current_role in ('admin', 'asset_manager')
        can_approve_dept = current_role == 'dept_manager'
        can_approve_finance = current_role == 'finance'

        return render_template('scraps.html',
                               display_list=display_list,
                               counts=counts,
                               stage=stage,
                               current_role=current_role,
                               my_count=len(my_pending),
                               can_approve_admin=can_approve_admin,
                               can_approve_dept=can_approve_dept,
                               can_approve_finance=can_approve_finance)
    finally:
        db.close()


@app.route('/scraps/<app_id>/approve', methods=['POST'])
def scrap_approve(app_id):
    db = next(get_db_session())
    try:
        user = get_current_user()
        stage = request.form.get('stage')
        action = request.form.get('action')
        comment = request.form.get('comment', '')

        approved = (action == 'approve')
        approver_id = user.id if user else None

        result = ScrapService.approve_scrap(
            application_id=app_id,
            approver_id=approver_id,
            approve_stage=stage,
            approved=approved,
            comment=comment
        )

        if result.get('success'):
            stage_cn = {'admin': '资产管理员', 'dept': '部门负责人', 'finance': '财务'}
            flash(f'{stage_cn.get(stage, stage)}审批已{"通过" if approved else "拒绝"}', 'success')
        else:
            flash(f'操作失败：{result.get("error", "未知错误")}', 'danger')

        return redirect(url_for('scraps'))
    finally:
        db.close()


@app.route('/api/dashboard/category_chart')
def api_category_chart():
    db = next(get_db_session())
    try:
        labels = []
        data_inuse = []
        data_idle = []
        data_stock = []

        categories = db.query(AssetCategory).order_by(AssetCategory.category_name).all()
        for cat in categories:
            cat_assets = db.query(Asset).filter(
                Asset.category_id == cat.id,
                Asset.status != 'scrapped'
            ).all()
            cat_assets = [a for a in cat_assets if a is not None]
            if len(cat_assets) > 0:
                labels.append(cat.category_name)
                in_use = sum(1 for a in cat_assets if a.status == 'in_use')
                idle = sum(1 for a in cat_assets if (a.is_idle or a.status == 'idle'))
                stock = len(cat_assets) - in_use - idle
                data_inuse.append(in_use)
                data_idle.append(max(0, idle))
                data_stock.append(max(0, stock))

        return jsonify({
            'labels': labels,
            'datasets': [
                {'label': '在用', 'data': data_inuse, 'backgroundColor': 'rgba(13,110,253,0.7)'},
                {'label': '在库', 'data': data_stock, 'backgroundColor': 'rgba(108,117,125,0.7)'},
                {'label': '闲置', 'data': data_idle, 'backgroundColor': 'rgba(255,193,7,0.7)'},
            ]
        })
    finally:
        db.close()


@app.route('/api/dashboard/category_utilization_pie')
def api_category_utilization_pie():
    db = next(get_db_session())
    try:
        labels = []
        data = []
        colors = [
            'rgba(13,110,253,0.8)',
            'rgba(25,135,84,0.8)',
            'rgba(255,193,7,0.8)',
            'rgba(220,53,69,0.8)',
            'rgba(111,66,193,0.8)',
            'rgba(13,202,240,0.8)',
            'rgba(253,126,20,0.8)',
            'rgba(102,16,242,0.8)',
            'rgba(32,201,151,0.8)',
            'rgba(214,51,132,0.8)',
            'rgba(248,249,250,0.8)',
            'rgba(108,117,125,0.8)',
        ]

        categories = db.query(AssetCategory).order_by(AssetCategory.category_name).all()
        for cat in categories:
            cat_assets = db.query(Asset).filter(
                Asset.category_id == cat.id,
                Asset.status != 'scrapped'
            ).all()
            cat_assets = [a for a in cat_assets if a is not None]
            total = len(cat_assets)
            if total > 0:
                in_use = sum(1 for a in cat_assets if a.status == 'in_use')
                utilization = round(in_use / total * 100, 1)
                labels.append(f"{cat.category_name} ({utilization}%)")
                data.append(in_use)

        return jsonify({
            'labels': labels,
            'datasets': [{
                'data': data,
                'backgroundColor': colors[:len(data)],
                'borderColor': '#fff',
                'borderWidth': 2
            }]
        })
    finally:
        db.close()


@app.route('/api/dashboard/status_chart')
def api_status_chart():
    db = next(get_db_session())
    try:
        labels = []
        data = []
        colors = [
            'rgba(13,110,253,0.8)',
            'rgba(108,117,125,0.8)',
            'rgba(255,193,7,0.8)',
            'rgba(220,53,69,0.8)',
        ]
        status_map = [
            ('in_use', '在用'),
            ('in_stock', '在库'),
            ('idle', '闲置'),
            ('scrapped', '已报废'),
        ]
        for status, label in status_map:
            count = db.query(Asset).filter(Asset.status == status).count()
            if count > 0:
                labels.append(label)
                data.append(count)
        return jsonify({
            'labels': labels,
            'datasets': [{
                'data': data,
                'backgroundColor': colors[:len(data)]
            }]
        })
    finally:
        db.close()


@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html'), 404


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5001))
    logger.info(f"Starting Web Application on http://127.0.0.1:{port}")
    print("\n" + "=" * 60)
    print("  企业级固定资产管理系统 Web 界面已启动")
    print(f"  访问地址: http://127.0.0.1:{port}")
    print("  Ctrl+C 停止服务")
    print("=" * 60 + "\n")
    app.run(host='0.0.0.0', port=port, debug=False)
