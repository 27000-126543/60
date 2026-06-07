import os
import calendar
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Tuple
from .database import SessionLocal, config
from .models import Asset, DepreciationRecord
from .utils import get_logger, ensure_directories, get_period_str, format_amount
from .operation_log import OperationLogService
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

logger = get_logger('depreciation')


class DepreciationService:

    @staticmethod
    def calculate_monthly_depreciation(asset: Asset) -> float:
        """按年限平均法计算月折旧额"""
        if asset.useful_life_years <= 0:
            return 0.0
        residual_value = asset.purchase_price * asset.residual_value_rate
        depreciable_amount = asset.purchase_price - residual_value
        total_months = asset.useful_life_years * 12
        if total_months <= 0:
            return 0.0
        return round(depreciable_amount / total_months, 2)

    @staticmethod
    def calculate_days_in_month(d: date) -> int:
        return calendar.monthrange(d.year, d.month)[1]

    @staticmethod
    def should_depreciate_today(asset: Asset, calc_date: date) -> bool:
        """判断资产在计算日是否应计提折旧"""
        if asset.status in ('scrapped', 'scrapping'):
            return False
        if asset.purchase_date > calc_date:
            return False
        return True

    @staticmethod
    def get_accumulated_depreciation(asset_id: str, calc_date: date, db) -> float:
        records = db.query(DepreciationRecord).filter(
            DepreciationRecord.asset_id == asset_id,
            DepreciationRecord.depreciation_date < calc_date
        ).all()
        return round(sum(r.monthly_depreciation for r in records), 2)

    @staticmethod
    def calculate_daily_depreciation(calc_date: date = None) -> Dict:
        """每日执行折旧计算"""
        if calc_date is None:
            calc_date = date.today()

        db = SessionLocal()
        processed = 0
        skipped = 0
        total_monthly_amount = 0.0
        errors = []

        try:
            logger.info(f"Starting depreciation calculation for {calc_date}")

            is_month_end = (calc_date.day == DepreciationService.calculate_days_in_month(calc_date))

            batch_size = 500
            offset = 0

            while True:
                assets = db.query(Asset).filter(
                    Asset.status.notin_(['scrapped', 'scrapping']),
                    Asset.purchase_date <= calc_date
                ).offset(offset).limit(batch_size).all()

                if not assets:
                    break

                for asset in assets:
                    try:
                        existing = db.query(DepreciationRecord).filter(
                            DepreciationRecord.asset_id == asset.id,
                            DepreciationRecord.depreciation_date == calc_date
                        ).first()
                        if existing:
                            skipped += 1
                            continue

                        monthly_dep = DepreciationService.calculate_monthly_depreciation(asset)
                        if monthly_dep <= 0:
                            skipped += 1
                            continue

                        accumulated = DepreciationService.get_accumulated_depreciation(asset.id, calc_date, db)
                        new_accumulated = round(accumulated + monthly_dep, 2)
                        net_value = round(asset.purchase_price - new_accumulated, 2)

                        residual_value = asset.purchase_price * asset.residual_value_rate
                        if net_value < residual_value:
                            net_value = round(residual_value, 2)
                            monthly_dep = round(new_accumulated - accumulated - (new_accumulated - accumulated - (asset.purchase_price - residual_value - accumulated)), 2)
                            if monthly_dep < 0:
                                monthly_dep = 0

                        record = DepreciationRecord(
                            asset_id=asset.id,
                            period=get_period_str(calc_date),
                            depreciation_date=calc_date,
                            original_value=asset.purchase_price,
                            monthly_depreciation=monthly_dep,
                            accumulated_depreciation=new_accumulated,
                            net_value=net_value,
                            depreciation_method='straight_line'
                        )
                        db.add(record)
                        processed += 1
                        total_monthly_amount += monthly_dep

                    except Exception as e:
                        errors.append({'asset_id': asset.id, 'asset_code': asset.asset_code, 'error': str(e)})
                        logger.error(f"Depreciation error for asset {asset.asset_code}: {str(e)}")
                        continue

                db.commit()
                offset += batch_size

            logger.info(f"Depreciation calculation completed: processed={processed}, skipped={skipped}, total={total_monthly_amount:.2f}")

            if errors:
                OperationLogService.log(
                    operation_type='depreciation_errors',
                    operation_module='depreciation',
                    operation_detail=f'折旧计算发生{len(errors)}个错误',
                    db=db
                )

            return {
                'success': True,
                'calc_date': str(calc_date),
                'processed_count': processed,
                'skipped_count': skipped,
                'total_depreciation': round(total_monthly_amount, 2),
                'error_count': len(errors),
                'errors': errors[:20]
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Depreciation calculation failed: {str(e)}")
            return {
                'success': False,
                'error': str(e),
                'processed_count': processed,
                'skipped_count': skipped
            }
        finally:
            db.close()

    @staticmethod
    def generate_depreciation_detail_report(period: str = None, output_path: str = None) -> Optional[str]:
        """生成折旧明细表Excel"""
        if period is None:
            period = get_period_str(date.today())

        db = SessionLocal()
        try:
            ensure_directories()
            exports_dir = config.get('storage', {}).get('exports_dir', './data/exports')
            if not os.path.isabs(exports_dir):
                exports_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', exports_dir)

            records = db.query(DepreciationRecord).filter(
                DepreciationRecord.period == period
            ).order_by(DepreciationRecord.depreciation_date.desc()).all()

            if not records:
                logger.warning(f"No depreciation records found for period {period}")
                return None

            data = []
            for r in records:
                asset = r.asset
                dept_name = ''
                category_name = ''
                location_name = ''
                if asset:
                    if asset.department:
                        dept_name = asset.department.dept_name
                    if asset.category:
                        category_name = asset.category.category_name
                    if asset.location:
                        location_name = asset.location.location_name

                data.append({
                    '资产编号': asset.asset_code if asset else '',
                    '资产名称': asset.asset_name if asset else '',
                    '资产类别': category_name,
                    '所属部门': dept_name,
                    '存放位置': location_name,
                    '折旧期间': r.period,
                    '折旧日期': str(r.depreciation_date),
                    '资产原值': format_amount(r.original_value),
                    '本月折旧额': format_amount(r.monthly_depreciation),
                    '累计折旧': format_amount(r.accumulated_depreciation),
                    '资产净值': format_amount(r.net_value),
                    '折旧方法': '年限平均法'
                })

            if output_path is None:
                output_path = os.path.join(exports_dir, f'折旧明细表_{period}.xlsx')

            wb = Workbook()
            ws = wb.active
            ws.title = '折旧明细'

            if data:
                headers = list(data[0].keys())
                header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
                header_font = Font(bold=True, color='FFFFFF', size=11)

                for col_idx, header in enumerate(headers, 1):
                    cell = ws.cell(row=1, column=col_idx, value=header)
                    cell.fill = header_fill
                    cell.font = header_font
                    cell.alignment = Alignment(horizontal='center', vertical='center')

                for row_idx, row_data in enumerate(data, 2):
                    for col_idx, header in enumerate(headers, 1):
                        cell = ws.cell(row=row_idx, column=col_idx, value=row_data.get(header, ''))
                        cell.alignment = Alignment(horizontal='center', vertical='center')

                for col_idx in range(1, len(headers) + 1):
                    ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = 18

            total_row = len(data) + 2
            ws.cell(row=total_row, column=1, value='合计').font = Font(bold=True)
            total_monthly = round(sum(r.monthly_depreciation for r in records), 2)
            ws.cell(row=total_row, column=9, value=format_amount(total_monthly)).font = Font(bold=True)

            wb.save(output_path)
            logger.info(f"Depreciation detail report generated: {output_path}")
            return output_path
        except Exception as e:
            logger.error(f"Generate depreciation report failed: {str(e)}")
            return None
        finally:
            db.close()

    @staticmethod
    def query_depreciation_records(
        asset_id: str = None,
        asset_code: str = None,
        period: str = None,
        start_date: date = None,
        end_date: date = None,
        page: int = 1,
        page_size: int = 100,
        db=None
    ) -> Dict:
        if db is None:
            db = SessionLocal()
            should_close = True
        else:
            should_close = False

        try:
            query = db.query(DepreciationRecord)

            if asset_id:
                query = query.filter(DepreciationRecord.asset_id == asset_id)
            if asset_code:
                query = query.join(Asset).filter(Asset.asset_code.like(f'%{asset_code}%'))
            if period:
                query = query.filter(DepreciationRecord.period == period)
            if start_date:
                query = query.filter(DepreciationRecord.depreciation_date >= start_date)
            if end_date:
                query = query.filter(DepreciationRecord.depreciation_date <= end_date)

            total = query.count()
            records = query.order_by(DepreciationRecord.depreciation_date.desc()) \
                .offset((page - 1) * page_size) \
                .limit(page_size) \
                .all()

            return {
                'total': total,
                'page': page,
                'page_size': page_size,
                'records': [
                    {
                        'id': r.id,
                        'asset_code': r.asset.asset_code if r.asset else '',
                        'asset_name': r.asset.asset_name if r.asset else '',
                        'period': r.period,
                        'depreciation_date': str(r.depreciation_date),
                        'original_value': r.original_value,
                        'monthly_depreciation': r.monthly_depreciation,
                        'accumulated_depreciation': r.accumulated_depreciation,
                        'net_value': r.net_value
                    } for r in records
                ]
            }
        finally:
            if should_close:
                db.close()
