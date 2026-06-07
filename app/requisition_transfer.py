import random
from datetime import datetime, date
from typing import Dict, Optional, List
from .database import SessionLocal
from .models import (
    Asset, Employee, Department, Requisition, Transfer, StorageLocation
)
from .utils import get_logger
from .operation_log import OperationLogService

logger = get_logger('requisition_transfer')


class RequisitionService:

    @staticmethod
    def generate_requisition_no() -> str:
        now = datetime.now()
        return f"REQ{now.strftime('%Y%m%d%H%M%S')}{random.randint(1000, 9999)}"

    @staticmethod
    def validate_employee_qualification(employee_id: str, asset_id: str, db) -> Dict:
        """校验领用人资质"""
        try:
            employee = db.query(Employee).filter(Employee.id == employee_id).first()
            if not employee:
                return {'valid': False, 'reason': '员工不存在'}
            if not employee.is_active:
                return {'valid': False, 'reason': '员工已离职'}

            asset = db.query(Asset).filter(Asset.id == asset_id).first()
            if not asset:
                return {'valid': False, 'reason': '资产不存在'}
            if asset.status != 'in_stock':
                return {'valid': False, 'reason': f'资产状态异常: {asset.status}'}
            if asset.is_idle and asset.status == 'idle':
                pass

            pending_count = db.query(Requisition).filter(
                Requisition.applicant_id == employee_id,
                Requisition.status.in_(['pending', 'approved'])
            ).count()
            if pending_count >= 10:
                return {'valid': False, 'reason': '待处理领用申请过多'}

            using_count = db.query(Asset).filter(
                Asset.user_id == employee_id,
                Asset.status == 'in_use'
            ).count()
            if using_count >= 20:
                return {'valid': False, 'reason': '个人领用资产已达上限'}

            return {'valid': True, 'reason': ''}
        except Exception as e:
            return {'valid': False, 'reason': f'校验异常: {str(e)}'}

    @staticmethod
    def create_requisition(
        applicant_id: str,
        asset_id: str,
        purpose: str = None,
        expected_return_date: date = None
    ) -> Dict:
        db = SessionLocal()
        try:
            validation = RequisitionService.validate_employee_qualification(applicant_id, asset_id, db)
            if not validation['valid']:
                logger.warning(f"Requisition validation failed: {validation['reason']}")
                return {'success': False, 'error': validation['reason']}

            asset = db.query(Asset).filter(Asset.id == asset_id).first()
            existing_req = db.query(Requisition).filter(
                Requisition.asset_id == asset_id,
                Requisition.status.in_(['pending', 'approved'])
            ).first()
            if existing_req:
                return {'success': False, 'error': '该资产已有待处理的领用申请'}

            requisition = Requisition(
                requisition_no=RequisitionService.generate_requisition_no(),
                applicant_id=applicant_id,
                asset_id=asset_id,
                purpose=purpose,
                expected_return_date=expected_return_date,
                status='pending'
            )
            db.add(requisition)
            db.flush()

            OperationLogService.log(
                operation_type='create_requisition',
                operation_module='requisition',
                asset_id=asset_id,
                asset_code=asset.asset_code,
                asset_name=asset.asset_name,
                operator_id=applicant_id,
                operation_detail=f'提交领用申请，申请号：{requisition.requisition_no}，用途：{purpose or ""}',
                db=db
            )

            db.commit()
            logger.info(f"Requisition created: {requisition.requisition_no}")
            return {
                'success': True,
                'requisition_no': requisition.requisition_no,
                'requisition_id': requisition.id
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Create requisition error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def review_requisition(
        requisition_id: str,
        reviewer_id: str,
        approved: bool,
        comment: str = None
    ) -> Dict:
        db = SessionLocal()
        try:
            requisition = db.query(Requisition).filter(Requisition.id == requisition_id).first()
            if not requisition:
                return {'success': False, 'error': '申请不存在'}
            if requisition.status != 'pending':
                return {'success': False, 'error': f'申请当前状态为{requisition.status}，无需审批'}

            asset = db.query(Asset).filter(Asset.id == requisition.asset_id).first()

            if approved:
                requisition.status = 'approved'
                requisition.reviewer_id = reviewer_id
                requisition.review_comment = comment
                requisition.review_date = datetime.now()

                if asset:
                    if asset.location_id:
                        old_loc = db.query(StorageLocation).filter(StorageLocation.id == asset.location_id).first()
                        if old_loc and old_loc.current_count > 0:
                            old_loc.current_count -= 1

                    applicant = db.query(Employee).filter(Employee.id == requisition.applicant_id).first()
                    asset.status = 'in_use'
                    asset.user_id = requisition.applicant_id
                    if applicant:
                        asset.department_id = applicant.department_id
                    asset.is_idle = False
                    asset.idle_since = None
                    requisition.received_date = date.today()

                    OperationLogService.log(
                        operation_type='approve_requisition',
                        operation_module='requisition',
                        asset_id=asset.id,
                        asset_code=asset.asset_code,
                        asset_name=asset.asset_name,
                        operator_id=reviewer_id,
                        operation_detail=f'领用申请{requisition.requisition_no}审批通过',
                        db=db
                    )
            else:
                requisition.status = 'rejected'
                requisition.reviewer_id = reviewer_id
                requisition.review_comment = comment
                requisition.review_date = datetime.now()

                if asset:
                    OperationLogService.log(
                        operation_type='reject_requisition',
                        operation_module='requisition',
                        asset_id=asset.id,
                        asset_code=asset.asset_code,
                        asset_name=asset.asset_name,
                        operator_id=reviewer_id,
                        operation_detail=f'领用申请{requisition.requisition_no}被拒绝: {comment or ""}',
                        db=db
                    )

            db.commit()
            logger.info(f"Requisition {requisition.requisition_no} reviewed: {'approved' if approved else 'rejected'}")
            return {'success': True, 'status': requisition.status}
        except Exception as e:
            db.rollback()
            logger.error(f"Review requisition error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def return_asset(requisition_id: str, handler_id: str = None) -> Dict:
        db = SessionLocal()
        try:
            requisition = db.query(Requisition).filter(Requisition.id == requisition_id).first()
            if not requisition:
                return {'success': False, 'error': '申请不存在'}
            if requisition.status != 'approved':
                return {'success': False, 'error': f'申请状态为{requisition.status}，不能归还'}

            asset = db.query(Asset).filter(Asset.id == requisition.asset_id).first()
            if not asset:
                return {'success': False, 'error': '资产不存在'}

            asset.status = 'in_stock'
            asset.user_id = None
            asset.is_idle = False
            asset.idle_since = None

            from .procurement import ProcurementService
            new_loc_id = ProcurementService.allocate_location(asset.category_id, db)
            if new_loc_id:
                if asset.location_id:
                    old_loc = db.query(StorageLocation).filter(StorageLocation.id == asset.location_id).first()
                    if old_loc and old_loc.current_count > 0:
                        old_loc.current_count -= 1
                asset.location_id = new_loc_id
                new_loc = db.query(StorageLocation).filter(StorageLocation.id == new_loc_id).first()
                if new_loc:
                    new_loc.current_count += 1

            requisition.status = 'returned'

            OperationLogService.log(
                operation_type='return_asset',
                operation_module='requisition',
                asset_id=asset.id,
                asset_code=asset.asset_code,
                asset_name=asset.asset_name,
                operator_id=handler_id,
                operation_detail=f'资产归还，关联申请：{requisition.requisition_no}',
                db=db
            )

            db.commit()
            logger.info(f"Asset returned: {asset.asset_code}")
            return {'success': True, 'asset_code': asset.asset_code}
        except Exception as e:
            db.rollback()
            logger.error(f"Return asset error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()


class TransferService:

    @staticmethod
    def generate_transfer_no() -> str:
        now = datetime.now()
        return f"TRF{now.strftime('%Y%m%d%H%M%S')}{random.randint(1000, 9999)}"

    @staticmethod
    def create_transfer(
        asset_id: str,
        to_department_id: str,
        applicant_id: str,
        to_location_id: str = None,
        to_user_id: str = None,
        reason: str = None
    ) -> Dict:
        db = SessionLocal()
        try:
            asset = db.query(Asset).filter(Asset.id == asset_id).first()
            if not asset:
                return {'success': False, 'error': '资产不存在'}
            if asset.status in ('scrapped', 'scrapping'):
                return {'success': False, 'error': '资产已报废或报废中'}

            from_dept_id = asset.department_id
            if not from_dept_id:
                return {'success': False, 'error': '资产当前未分配部门'}
            if from_dept_id == to_department_id:
                return {'success': False, 'error': '不能转移到同一部门'}

            transfer = Transfer(
                transfer_no=TransferService.generate_transfer_no(),
                asset_id=asset_id,
                from_department_id=from_dept_id,
                to_department_id=to_department_id,
                from_location_id=asset.location_id,
                to_location_id=to_location_id,
                from_user_id=asset.user_id,
                to_user_id=to_user_id,
                applicant_id=applicant_id,
                reason=reason,
                status='pending_src_dept'
            )
            db.add(transfer)
            db.flush()

            OperationLogService.log(
                operation_type='create_transfer',
                operation_module='transfer',
                asset_id=asset.id,
                asset_code=asset.asset_code,
                asset_name=asset.asset_name,
                operator_id=applicant_id,
                operation_detail=f'创建转移单{transfer.transfer_no}，原因：{reason or ""}',
                db=db
            )

            db.commit()
            logger.info(f"Transfer created: {transfer.transfer_no}")
            return {
                'success': True,
                'transfer_no': transfer.transfer_no,
                'transfer_id': transfer.id
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Create transfer error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def approve_transfer(
        transfer_id: str,
        approver_id: str,
        approve_stage: str,
        approved: bool,
        comment: str = None
    ) -> Dict:
        db = SessionLocal()
        try:
            transfer = db.query(Transfer).filter(Transfer.id == transfer_id).first()
            if not transfer:
                return {'success': False, 'error': '转移单不存在'}

            asset = db.query(Asset).filter(Asset.id == transfer.asset_id).first()
            now = datetime.now()

            if approve_stage == 'src_dept':
                if transfer.status != 'pending_src_dept':
                    return {'success': False, 'error': f'当前状态{transfer.status}，不能进行原部门审批'}
                if approved:
                    transfer.status = 'pending_dest_dept'
                    transfer.src_dept_approver_id = approver_id
                    transfer.src_dept_approve_date = now
                    transfer.src_dept_comment = comment
                else:
                    transfer.status = 'rejected'
                    transfer.src_dept_approver_id = approver_id
                    transfer.src_dept_approve_date = now
                    transfer.src_dept_comment = comment

            elif approve_stage == 'dest_dept':
                if transfer.status != 'pending_dest_dept':
                    return {'success': False, 'error': f'当前状态{transfer.status}，不能进行接收部门审批'}
                if approved:
                    transfer.status = 'approved'
                    transfer.dest_dept_approver_id = approver_id
                    transfer.dest_dept_approve_date = now
                    transfer.dest_dept_comment = comment
                    transfer.effective_date = date.today()

                    if asset:
                        if transfer.from_location_id:
                            old_loc = db.query(StorageLocation).filter(
                                StorageLocation.id == transfer.from_location_id
                            ).first()
                            if old_loc and old_loc.current_count > 0:
                                old_loc.current_count -= 1

                        asset.department_id = transfer.to_department_id
                        if transfer.to_location_id:
                            asset.location_id = transfer.to_location_id
                            new_loc = db.query(StorageLocation).filter(
                                StorageLocation.id == transfer.to_location_id
                            ).first()
                            if new_loc:
                                new_loc.current_count += 1
                        if transfer.to_user_id:
                            asset.user_id = transfer.to_user_id
                            asset.status = 'in_use'
                        else:
                            asset.user_id = None
                            asset.status = 'in_stock'

                else:
                    transfer.status = 'rejected'
                    transfer.dest_dept_approver_id = approver_id
                    transfer.dest_dept_approve_date = now
                    transfer.dest_dept_comment = comment
            else:
                return {'success': False, 'error': '无效的审批阶段'}

            OperationLogService.log(
                operation_type=f'approve_transfer_{approve_stage}',
                operation_module='transfer',
                asset_id=asset.id if asset else None,
                asset_code=asset.asset_code if asset else None,
                asset_name=asset.asset_name if asset else None,
                operator_id=approver_id,
                operation_detail=f'转移单{transfer.transfer_no}{approve_stage}{"通过" if approved else "拒绝"}',
                db=db
            )

            db.commit()
            logger.info(f"Transfer {transfer.transfer_no} {approve_stage}: {'approved' if approved else 'rejected'}")
            return {'success': True, 'status': transfer.status}
        except Exception as e:
            db.rollback()
            logger.error(f"Approve transfer error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()
