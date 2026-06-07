import random
from datetime import datetime, date
from typing import Dict, Optional
from .database import SessionLocal
from .models import (
    Asset, ScrapApplication, Employee, Department, StorageLocation,
    DepreciationRecord
)
from .utils import get_logger, format_amount
from .operation_log import OperationLogService

logger = get_logger('scrap')


class ScrapService:

    @staticmethod
    def generate_scrap_no() -> str:
        now = datetime.now()
        return f"SCP{now.strftime('%Y%m%d%H%M%S')}{random.randint(1000, 9999)}"

    @staticmethod
    def get_current_net_value(asset: Asset, db) -> float:
        latest = db.query(DepreciationRecord).filter(
            DepreciationRecord.asset_id == asset.id
        ).order_by(DepreciationRecord.depreciation_date.desc()).first()
        if latest:
            return latest.net_value
        return asset.purchase_price

    @staticmethod
    def create_scrap_application(asset_id: str, applicant_id: str, reason: str) -> Dict:
        """提交资产报废申请"""
        db = SessionLocal()
        try:
            asset = db.query(Asset).filter(Asset.id == asset_id).first()
            if not asset:
                return {'success': False, 'error': '资产不存在'}
            if asset.status in ('scrapped', 'scrapping'):
                return {'success': False, 'error': '资产已报废或报废中'}

            applicant = db.query(Employee).filter(Employee.id == applicant_id).first()
            if not applicant:
                return {'success': False, 'error': '申请人不存在'}

            existing = db.query(ScrapApplication).filter(
                ScrapApplication.asset_id == asset_id,
                ScrapApplication.status.in_(['pending_admin', 'pending_dept', 'pending_finance'])
            ).first()
            if existing:
                return {'success': False, 'error': '该资产已有待审批的报废申请'}

            net_value = ScrapService.get_current_net_value(asset, db)

            application = ScrapApplication(
                scrap_no=ScrapService.generate_scrap_no(),
                asset_id=asset_id,
                applicant_id=applicant_id,
                reason=reason,
                net_value=net_value,
                status='pending_admin'
            )
            db.add(application)

            asset.status = 'scrapping'

            OperationLogService.log(
                operation_type='create_scrap_application',
                operation_module='scrap',
                asset_id=asset.id,
                asset_code=asset.asset_code,
                asset_name=asset.asset_name,
                operator_id=applicant_id,
                operation_detail=f'提交报废申请{application.scrap_no}，原因：{reason}，净值：{format_amount(net_value)}',
                db=db
            )

            db.commit()
            logger.info(f"Scrap application created: {application.scrap_no}")
            return {
                'success': True,
                'scrap_no': application.scrap_no,
                'application_id': application.id,
                'net_value': net_value
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Create scrap application error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def approve_scrap(
        application_id: str,
        approver_id: str,
        approve_stage: str,
        approved: bool,
        comment: str = None
    ) -> Dict:
        """
        三级审批：
        - admin: 资产管理员审批
        - dept: 部门负责人审批
        - finance: 财务审批
        """
        db = SessionLocal()
        try:
            application = db.query(ScrapApplication).filter(
                ScrapApplication.id == application_id
            ).first()
            if not application:
                return {'success': False, 'error': '报废申请不存在'}

            asset = db.query(Asset).filter(Asset.id == application.asset_id).first()
            now = datetime.now()

            if approve_stage == 'admin':
                if application.status != 'pending_admin':
                    return {'success': False, 'error': f'当前状态{application.status}，不能进行资产管理员审批'}
                if approved:
                    application.status = 'pending_dept'
                else:
                    application.status = 'rejected'
                application.admin_approver_id = approver_id
                application.admin_approve_date = now
                application.admin_comment = comment

            elif approve_stage == 'dept':
                if application.status != 'pending_dept':
                    return {'success': False, 'error': f'当前状态{application.status}，不能进行部门负责人审批'}
                if approved:
                    application.status = 'pending_finance'
                else:
                    application.status = 'rejected'
                application.dept_approver_id = approver_id
                application.dept_approve_date = now
                application.dept_comment = comment

            elif approve_stage == 'finance':
                if application.status != 'pending_finance':
                    return {'success': False, 'error': f'当前状态{application.status}，不能进行财务审批'}
                if approved:
                    application.status = 'approved'
                    application.approved_date = date.today()

                    if asset:
                        asset.status = 'scrapped'
                        asset.scrap_date = date.today()

                        if asset.location_id:
                            loc = db.query(StorageLocation).filter(
                                StorageLocation.id == asset.location_id
                            ).first()
                            if loc and loc.current_count > 0:
                                loc.current_count -= 1

                        OperationLogService.log(
                            operation_type='scrap_asset',
                            operation_module='scrap',
                            asset_id=asset.id,
                            asset_code=asset.asset_code,
                            asset_name=asset.asset_name,
                            operator_id=approver_id,
                            operation_detail=f'资产报废完成，报废单号{application.scrap_no}，'
                                             f'报废净值：{format_amount(application.net_value)}',
                            db=db
                        )
                else:
                    application.status = 'rejected'
                    if asset:
                        asset.status = 'in_stock'
                application.finance_approver_id = approver_id
                application.finance_approve_date = now
                application.finance_comment = comment
            else:
                return {'success': False, 'error': '无效的审批阶段'}

            if application.status == 'rejected' and asset:
                if asset.status == 'scrapping':
                    asset.status = 'in_stock'

            OperationLogService.log(
                operation_type=f'approve_scrap_{approve_stage}',
                operation_module='scrap',
                asset_id=asset.id if asset else None,
                asset_code=asset.asset_code if asset else None,
                asset_name=asset.asset_name if asset else None,
                operator_id=approver_id,
                operation_detail=f'报废申请{application.scrap_no}{approve_stage}{"通过" if approved else "拒绝"}',
                db=db
            )

            db.commit()
            logger.info(f"Scrap {application.scrap_no} {approve_stage}: {'approved' if approved else 'rejected'}")
            return {'success': True, 'status': application.status}
        except Exception as e:
            db.rollback()
            logger.error(f"Approve scrap error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def get_pending_approvals(approver_role: str, department_id: str = None, db=None) -> Dict:
        """获取待审批的报废申请"""
        if db is None:
            db = SessionLocal()
            should_close = True
        else:
            should_close = False

        try:
            query = db.query(ScrapApplication)
            if approver_role == 'admin':
                query = query.filter(ScrapApplication.status == 'pending_admin')
            elif approver_role == 'dept_manager':
                query = query.filter(ScrapApplication.status == 'pending_dept')
                if department_id:
                    query = query.join(Asset).filter(Asset.department_id == department_id)
            elif approver_role == 'finance':
                query = query.filter(ScrapApplication.status == 'pending_finance')

            applications = query.order_by(ScrapApplication.created_at.desc()).all()
            return {
                'success': True,
                'count': len(applications),
                'applications': [
                    {
                        'scrap_no': a.scrap_no,
                        'asset_code': a.asset.asset_code if a.asset else '',
                        'asset_name': a.asset.asset_name if a.asset else '',
                        'purchase_price': a.asset.purchase_price if a.asset else 0,
                        'net_value': a.net_value,
                        'reason': a.reason,
                        'applicant': a.applicant.emp_name if a.applicant else '',
                        'status': a.status,
                        'created_at': a.created_at
                    } for a in applications
                ]
            }
        finally:
            if should_close:
                db.close()
