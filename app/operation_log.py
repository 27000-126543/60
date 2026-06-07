from datetime import datetime
from typing import Optional
from .database import SessionLocal
from .models import OperationLog, Asset, Employee
from .utils import get_logger

logger = get_logger('operation_log')


class OperationLogService:

    @staticmethod
    def log(
        operation_type: str,
        operation_module: str,
        asset_id: Optional[str] = None,
        asset_code: Optional[str] = None,
        asset_name: Optional[str] = None,
        operator_id: Optional[str] = None,
        operator_name: Optional[str] = None,
        operation_detail: Optional[str] = None,
        ip_address: Optional[str] = None,
        status: str = 'success',
        error_message: Optional[str] = None,
        db=None
    ):
        try:
            if db is None:
                db = SessionLocal()
                should_close = True
            else:
                should_close = False

            if asset_id and not (asset_code and asset_name):
                asset = db.query(Asset).filter(Asset.id == asset_id).first()
                if asset:
                    asset_code = asset_code or asset.asset_code
                    asset_name = asset_name or asset.asset_name

            if operator_id and not operator_name:
                emp = db.query(Employee).filter(Employee.id == operator_id).first()
                if emp:
                    operator_name = emp.emp_name

            log = OperationLog(
                operation_type=operation_type,
                operation_module=operation_module,
                asset_id=asset_id,
                asset_code=asset_code,
                asset_name=asset_name,
                operator_id=operator_id,
                operator_name=operator_name,
                operation_detail=operation_detail,
                ip_address=ip_address,
                status=status,
                error_message=error_message
            )
            db.add(log)
            db.commit()
            logger.info(f"[{operation_module}] {operation_type} - {asset_code or ''} - {operator_name or 'system'}")
        except Exception as e:
            logger.error(f"Failed to write operation log: {str(e)}")
            try:
                db.rollback()
            except:
                pass
        finally:
            if should_close and db:
                db.close()

    @staticmethod
    def query_logs(
        asset_code: Optional[str] = None,
        asset_name: Optional[str] = None,
        location: Optional[str] = None,
        status: Optional[str] = None,
        operation_type: Optional[str] = None,
        operation_module: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        operator_name: Optional[str] = None,
        page: int = 1,
        page_size: int = 100,
        db=None
    ):
        try:
            if db is None:
                db = SessionLocal()
                should_close = True
            else:
                should_close = False

            query = db.query(OperationLog)

            if asset_code:
                query = query.filter(OperationLog.asset_code.like(f'%{asset_code}%'))
            if asset_name:
                query = query.filter(OperationLog.asset_name.like(f'%{asset_name}%'))
            if status:
                query = query.filter(OperationLog.status == status)
            if operation_type:
                query = query.filter(OperationLog.operation_type == operation_type)
            if operation_module:
                query = query.filter(OperationLog.operation_module == operation_module)
            if operator_name:
                query = query.filter(OperationLog.operator_name.like(f'%{operator_name}%'))
            if start_time:
                query = query.filter(OperationLog.created_at >= start_time)
            if end_time:
                query = query.filter(OperationLog.created_at <= end_time)

            total = query.count()
            logs = query.order_by(OperationLog.created_at.desc()) \
                .offset((page - 1) * page_size) \
                .limit(page_size) \
                .all()

            return {
                'total': total,
                'page': page,
                'page_size': page_size,
                'logs': [
                    {
                        'id': l.id,
                        'operation_type': l.operation_type,
                        'operation_module': l.operation_module,
                        'asset_id': l.asset_id,
                        'asset_code': l.asset_code,
                        'asset_name': l.asset_name,
                        'operator_id': l.operator_id,
                        'operator_name': l.operator_name,
                        'operation_detail': l.operation_detail,
                        'ip_address': l.ip_address,
                        'status': l.status,
                        'error_message': l.error_message,
                        'created_at': l.created_at
                    } for l in logs
                ]
            }
        finally:
            if should_close and db:
                db.close()

    @staticmethod
    def batch_export_logs(
        asset_code: Optional[str] = None,
        asset_name: Optional[str] = None,
        status: Optional[str] = None,
        operation_type: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        db=None
    ):
        try:
            if db is None:
                db = SessionLocal()
                should_close = True
            else:
                should_close = False

            query = db.query(OperationLog)

            if asset_code:
                query = query.filter(OperationLog.asset_code.like(f'%{asset_code}%'))
            if asset_name:
                query = query.filter(OperationLog.asset_name.like(f'%{asset_name}%'))
            if status:
                query = query.filter(OperationLog.status == status)
            if operation_type:
                query = query.filter(OperationLog.operation_type == operation_type)
            if start_time:
                query = query.filter(OperationLog.created_at >= start_time)
            if end_time:
                query = query.filter(OperationLog.created_at <= end_time)

            logs = query.order_by(OperationLog.created_at.desc()).all()
            return [
                {
                    '操作时间': l.created_at.strftime('%Y-%m-%d %H:%M:%S'),
                    '操作模块': l.operation_module,
                    '操作类型': l.operation_type,
                    '资产编号': l.asset_code or '',
                    '资产名称': l.asset_name or '',
                    '操作人': l.operator_name or '',
                    '操作详情': l.operation_detail or '',
                    'IP地址': l.ip_address or '',
                    '状态': l.status,
                    '错误信息': l.error_message or ''
                } for l in logs
            ]
        finally:
            if should_close and db:
                db.close()
