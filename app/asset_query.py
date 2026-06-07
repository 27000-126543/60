import os
from datetime import datetime, date
from typing import Dict, List, Optional
from .database import SessionLocal, config
from .models import (
    Asset, AssetCategory, Department, StorageLocation, Employee,
    DepreciationRecord
)
from .utils import get_logger, ensure_directories, format_amount
from .operation_log import OperationLogService
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

logger = get_logger('asset_query')


class AssetQueryService:

    STATUS_MAP = {
        'in_stock': '在库',
        'in_use': '在用',
        'idle': '闲置',
        'scrapping': '报废中',
        'scrapped': '已报废',
        'transferred': '转移中'
    }

    @staticmethod
    def query_assets(
        asset_code: str = None,
        asset_name: str = None,
        category_code: str = None,
        category_name: str = None,
        department_id: str = None,
        department_name: str = None,
        location_id: str = None,
        location_name: str = None,
        status: str = None,
        user_id: str = None,
        user_name: str = None,
        serial_number: str = None,
        purchase_order_no: str = None,
        purchase_start_date: date = None,
        purchase_end_date: date = None,
        min_price: float = None,
        max_price: float = None,
        is_idle: bool = None,
        page: int = 1,
        page_size: int = 100,
        db=None
    ) -> Dict:
        """多条件组合查询资产"""
        if db is None:
            db = SessionLocal()
            should_close = True
        else:
            should_close = False

        try:
            query = db.query(Asset)

            if asset_code:
                query = query.filter(Asset.asset_code.like(f'%{asset_code}%'))
            if asset_name:
                query = query.filter(Asset.asset_name.like(f'%{asset_name}%'))
            if category_code:
                query = query.join(AssetCategory, Asset.category_id == AssetCategory.id) \
                    .filter(AssetCategory.category_code.like(f'%{category_code}%'))
            if category_name:
                query = query.join(AssetCategory, Asset.category_id == AssetCategory.id) \
                    .filter(AssetCategory.category_name.like(f'%{category_name}%'))
            if department_id:
                query = query.filter(Asset.department_id == department_id)
            if department_name:
                query = query.join(Department, Asset.department_id == Department.id) \
                    .filter(Department.dept_name.like(f'%{department_name}%'))
            if location_id:
                query = query.filter(Asset.location_id == location_id)
            if location_name:
                query = query.join(StorageLocation, Asset.location_id == StorageLocation.id) \
                    .filter(StorageLocation.location_name.like(f'%{location_name}%'))
            if status:
                query = query.filter(Asset.status == status)
            if user_id:
                query = query.filter(Asset.user_id == user_id)
            if user_name:
                query = query.join(Employee, Asset.user_id == Employee.id) \
                    .filter(Employee.emp_name.like(f'%{user_name}%'))
            if serial_number:
                query = query.filter(Asset.serial_number.like(f'%{serial_number}%'))
            if purchase_order_no:
                query = query.filter(Asset.purchase_order_no.like(f'%{purchase_order_no}%'))
            if purchase_start_date:
                query = query.filter(Asset.purchase_date >= purchase_start_date)
            if purchase_end_date:
                query = query.filter(Asset.purchase_date <= purchase_end_date)
            if min_price is not None:
                query = query.filter(Asset.purchase_price >= min_price)
            if max_price is not None:
                query = query.filter(Asset.purchase_price <= max_price)
            if is_idle is not None:
                query = query.filter(Asset.is_idle == is_idle)

            total = query.count()
            assets = query.order_by(Asset.created_at.desc()) \
                .offset((page - 1) * page_size) \
                .limit(page_size) \
                .all()

            result_list = []
            for asset in assets:
                latest_dep = db.query(DepreciationRecord).filter(
                    DepreciationRecord.asset_id == asset.id
                ).order_by(DepreciationRecord.depreciation_date.desc()).first()

                result_list.append({
                    'id': asset.id,
                    'asset_code': asset.asset_code,
                    'asset_name': asset.asset_name,
                    'category_code': asset.category.category_code if asset.category else '',
                    'category_name': asset.category.category_name if asset.category else '',
                    'specification': asset.specification or '',
                    'brand': asset.brand or '',
                    'model': asset.model or '',
                    'serial_number': asset.serial_number or '',
                    'purchase_order_no': asset.purchase_order_no or '',
                    'purchase_date': str(asset.purchase_date),
                    'purchase_price': asset.purchase_price,
                    'supplier': asset.supplier or '',
                    'useful_life_years': asset.useful_life_years,
                    'department_code': asset.department.dept_code if asset.department else '',
                    'department_name': asset.department.dept_name if asset.department else '',
                    'location_code': asset.location.location_code if asset.location else '',
                    'location_name': asset.location.location_name if asset.location else '',
                    'user_code': asset.user.emp_code if asset.user else '',
                    'user_name': asset.user.emp_name if asset.user else '',
                    'status': asset.status,
                    'status_text': AssetQueryService.STATUS_MAP.get(asset.status, asset.status),
                    'is_idle': asset.is_idle,
                    'net_value': latest_dep.net_value if latest_dep else asset.purchase_price,
                    'accumulated_depreciation': latest_dep.accumulated_depreciation if latest_dep else 0,
                    'created_at': asset.created_at.strftime('%Y-%m-%d %H:%M:%S') if asset.created_at else ''
                })

            return {
                'success': True,
                'total': total,
                'page': page,
                'page_size': page_size,
                'total_pages': (total + page_size - 1) // page_size,
                'assets': result_list
            }
        except Exception as e:
            logger.error(f"Query assets error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            if should_close:
                db.close()

    @staticmethod
    def batch_export_assets(
        asset_code: str = None,
        asset_name: str = None,
        category_code: str = None,
        department_name: str = None,
        location_name: str = None,
        status: str = None,
        user_name: str = None,
        purchase_start_date: date = None,
        purchase_end_date: date = None,
        is_idle: bool = None,
        output_path: str = None
    ) -> Optional[str]:
        """按条件批量导出资产清单到Excel"""
        db = SessionLocal()
        try:
            result = AssetQueryService.query_assets(
                asset_code=asset_code,
                asset_name=asset_name,
                category_code=category_code,
                department_name=department_name,
                location_name=location_name,
                status=status,
                user_name=user_name,
                purchase_start_date=purchase_start_date,
                purchase_end_date=purchase_end_date,
                is_idle=is_idle,
                page=1,
                page_size=100000,
                db=db
            )

            if not result.get('success'):
                logger.error(f"Batch export query failed: {result.get('error')}")
                return None

            assets = result.get('assets', [])
            if not assets:
                logger.warning("No assets to export")
                return None

            ensure_directories()
            exports_dir = config.get('storage', {}).get('exports_dir', './data/exports')
            if not os.path.isabs(exports_dir):
                exports_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', exports_dir)

            if output_path is None:
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                output_path = os.path.join(exports_dir, f'资产清单_{timestamp}.xlsx')

            wb = Workbook()
            ws = wb.active
            ws.title = '资产清单'

            headers = [
                '资产编号', '资产名称', '类别编码', '类别名称', '规格型号', '品牌', '型号',
                '序列号', '采购单号', '采购日期', '采购价格（元）', '供应商', '使用年限（年）',
                '所属部门', '存放位置', '使用人', '状态', '是否闲置', '资产净值（元）',
                '累计折旧（元）', '创建时间'
            ]

            header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            header_font = Font(bold=True, color='FFFFFF', size=11)
            thin_border = Border(
                left=Side(style='thin'),
                right=Side(style='thin'),
                top=Side(style='thin'),
                bottom=Side(style='thin')
            )

            for col_idx, header in enumerate(headers, 1):
                cell = ws.cell(row=1, column=col_idx, value=header)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
                cell.border = thin_border

            for row_idx, asset in enumerate(assets, 2):
                row_data = [
                    asset.get('asset_code', ''),
                    asset.get('asset_name', ''),
                    asset.get('category_code', ''),
                    asset.get('category_name', ''),
                    asset.get('specification', ''),
                    asset.get('brand', ''),
                    asset.get('model', ''),
                    asset.get('serial_number', ''),
                    asset.get('purchase_order_no', ''),
                    asset.get('purchase_date', ''),
                    asset.get('purchase_price', 0),
                    asset.get('supplier', ''),
                    asset.get('useful_life_years', 0),
                    asset.get('department_name', ''),
                    asset.get('location_name', ''),
                    asset.get('user_name', ''),
                    asset.get('status_text', ''),
                    '是' if asset.get('is_idle') else '否',
                    asset.get('net_value', 0),
                    asset.get('accumulated_depreciation', 0),
                    asset.get('created_at', '')
                ]
                for col_idx, val in enumerate(row_data, 1):
                    cell = ws.cell(row=row_idx, column=col_idx, value=val)
                    cell.alignment = Alignment(horizontal='center', vertical='center')
                    cell.border = thin_border

            for col_idx in range(1, len(headers) + 1):
                ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = 18

            ws.freeze_panes = 'A2'

            total_row = len(assets) + 2
            ws.cell(row=total_row, column=1, value='合计').font = Font(bold=True)
            total_value = sum(a.get('purchase_price', 0) for a in assets)
            ws.cell(row=total_row, column=11, value=format_amount(total_value)).font = Font(bold=True)
            total_net = sum(a.get('net_value', 0) for a in assets)
            ws.cell(row=total_row, column=19, value=format_amount(total_net)).font = Font(bold=True)

            wb.save(output_path)

            OperationLogService.log(
                operation_type='batch_export_assets',
                operation_module='asset_query',
                operation_detail=f'导出资产清单共{len(assets)}条到：{output_path}',
                db=db
            )

            logger.info(f"Batch export completed: {len(assets)} assets to {output_path}")
            return output_path
        except Exception as e:
            logger.error(f"Batch export error: {str(e)}")
            return None
        finally:
            db.close()

    @staticmethod
    def get_asset_statistics(db=None) -> Dict:
        """获取资产概览统计"""
        if db is None:
            db = SessionLocal()
            should_close = True
        else:
            should_close = False

        try:
            total = db.query(Asset).count()
            in_stock = db.query(Asset).filter(Asset.status == 'in_stock').count()
            in_use = db.query(Asset).filter(Asset.status == 'in_use').count()
            scrapping = db.query(Asset).filter(Asset.status == 'scrapping').count()
            scrapped = db.query(Asset).filter(Asset.status == 'scrapped').count()
            idle = db.query(Asset).filter(Asset.is_idle == True).count()

            total_value = db.query(Asset).filter(Asset.status != 'scrapped').all()
            total_value_sum = sum(a.purchase_price for a in total_value)

            return {
                'success': True,
                'total': total,
                'in_stock': in_stock,
                'in_use': in_use,
                'scrapping': scrapping,
                'scrapped': scrapped,
                'idle': idle,
                'active': total - scrapped,
                'utilization_rate': round(in_use / (total - scrapped), 4) if (total - scrapped) > 0 else 0,
                'idle_rate': round(idle / (total - scrapped), 4) if (total - scrapped) > 0 else 0,
                'total_value': total_value_sum
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}
        finally:
            if should_close:
                db.close()
