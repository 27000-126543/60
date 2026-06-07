import os
import json
import qrcode
import random
import requests
from datetime import datetime, date
from typing import List, Dict, Optional
from .database import SessionLocal, config
from .models import (
    Asset, AssetCategory, StorageLocation, Department, Employee
)
from .utils import get_logger, ensure_directories
from .operation_log import OperationLogService

logger = get_logger('procurement')


class ProcurementService:

    @staticmethod
    def generate_asset_code(category_code: str, purchase_date: date) -> str:
        date_str = purchase_date.strftime('%Y%m%d')
        seq = random.randint(1000, 9999)
        return f"{category_code}-{date_str}-{seq}"

    @staticmethod
    def generate_qr_code(asset_code: str, asset_id: str) -> Optional[str]:
        ensure_directories()
        qr_dir = config.get('storage', {}).get('qr_codes_dir', './data/qr_codes')
        if not os.path.isabs(qr_dir):
            qr_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', qr_dir)

        try:
            qr_data = json.dumps({
                'asset_code': asset_code,
                'asset_id': asset_id,
                'type': 'fixed_asset'
            }, ensure_ascii=False)

            qr = qrcode.QRCode(
                version=1,
                error_correction=qrcode.constants.ERROR_CORRECT_H,
                box_size=10,
                border=4,
            )
            qr.add_data(qr_data)
            qr.make(fit=True)

            img = qr.make_image(fill_color="black", back_color="white")
            qr_size = config.get('printing', {}).get('qr_size', 300)
            img = img.resize((qr_size, qr_size))

            qr_path = os.path.join(qr_dir, f"{asset_code}.png")
            img.save(qr_path)
            logger.info(f"QR code generated: {qr_path}")
            return qr_path
        except Exception as e:
            logger.error(f"Failed to generate QR code for {asset_code}: {str(e)}")
            return None

    @staticmethod
    def allocate_location(category_id: str, db) -> Optional[str]:
        try:
            locations = db.query(StorageLocation).filter(
                StorageLocation.current_count < StorageLocation.capacity
            ).order_by(StorageLocation.current_count.asc()).all()

            if not locations:
                default_loc = db.query(StorageLocation).first()
                if default_loc:
                    return default_loc.id
                return None

            return locations[0].id
        except Exception as e:
            logger.error(f"Failed to allocate location: {str(e)}")
            return None

    @staticmethod
    def fetch_procurement_data() -> List[Dict]:
        """从采购系统抓取新购资产数据（支持模拟数据）"""
        procurement_cfg = config.get('procurement', {})
        api_url = procurement_cfg.get('api_url', '')
        api_token = procurement_cfg.get('api_token', '')

        if not api_url or 'example.com' in api_url:
            logger.warning("Procurement API not configured, using mock data")
            return ProcurementService._generate_mock_data()

        try:
            headers = {
                'Authorization': f'Bearer {api_token}',
                'Content-Type': 'application/json'
            }
            params = {
                'start_date': date.today().strftime('%Y-%m-%d'),
                'status': 'received'
            }
            response = requests.get(api_url, headers=headers, params=params, timeout=30)
            if response.status_code == 200:
                data = response.json()
                return data.get('assets', [])
            else:
                logger.error(f"Failed to fetch procurement data: {response.status_code}")
                return []
        except Exception as e:
            logger.error(f"Procurement API request failed: {str(e)}")
            return []

    @staticmethod
    def _generate_mock_data() -> List[Dict]:
        """生成模拟采购数据用于测试"""
        today = date.today()
        categories = [
            {'code': 'IT-HW-PC', 'name': '台式电脑', 'life': 5, 'rate': 0.05, 'price': 5000},
            {'code': 'IT-HW-LP', 'name': '笔记本电脑', 'life': 5, 'rate': 0.05, 'price': 8000},
            {'code': 'IT-HW-MN', 'name': '显示器', 'life': 5, 'rate': 0.05, 'price': 1500},
            {'code': 'OF-FR-CH', 'name': '办公椅', 'life': 5, 'rate': 0.05, 'price': 800},
            {'code': 'OF-FR-DK', 'name': '办公桌', 'life': 10, 'rate': 0.05, 'price': 2000},
            {'code': 'EL-HV-AC', 'name': '空调', 'life': 10, 'rate': 0.05, 'price': 4500},
            {'code': 'IT-HW-PR', 'name': '打印机', 'life': 5, 'rate': 0.05, 'price': 2500},
            {'code': 'IT-HW-SV', 'name': '服务器', 'life': 5, 'rate': 0.05, 'price': 30000},
        ]
        suppliers = ['联想集团', '戴尔中国', '惠普科技', '美的集团', '震旦办公', '华为技术']
        brands = ['Lenovo', 'Dell', 'HP', 'Huawei', 'Apple', 'ASUS']

        mock_assets = []
        n = random.randint(5, 20)
        for i in range(n):
            cat = random.choice(categories)
            mock_assets.append({
                'purchase_order_no': f'PO{today.strftime("%Y%m%d")}{random.randint(1000,9999)}',
                'category_code': cat['code'],
                'category_name': cat['name'],
                'asset_name': cat['name'],
                'specification': f'{random.choice(["标准版", "专业版", "企业版"])}',
                'brand': random.choice(brands),
                'model': f'Model-{random.randint(100, 999)}',
                'serial_number': f'SN{random.randint(100000, 999999)}{random.randint(1000, 9999)}',
                'purchase_date': today.strftime('%Y-%m-%d'),
                'purchase_price': round(cat['price'] * random.uniform(0.85, 1.15), 2),
                'quantity': 1,
                'supplier': random.choice(suppliers),
                'useful_life_years': cat['life'],
                'residual_value_rate': cat['rate']
            })
        return mock_assets

    @staticmethod
    def process_procurement_assets(procurement_data: List[Dict] = None) -> Dict:
        """处理采购入库，生成资产卡片"""
        db = SessionLocal()
        success_count = 0
        failed_count = 0
        failed_items = []
        created_assets = []

        try:
            if procurement_data is None:
                procurement_data = ProcurementService.fetch_procurement_data()

            logger.info(f"Processing {len(procurement_data)} procurement assets")

            for item in procurement_data:
                try:
                    category_code = item.get('category_code', '')
                    category = db.query(AssetCategory).filter(
                        AssetCategory.category_code == category_code
                    ).first()

                    if not category:
                        category = AssetCategory(
                            category_code=category_code,
                            category_name=item.get('category_name', category_code),
                            useful_life_years=item.get('useful_life_years', 5),
                            residual_value_rate=item.get('residual_value_rate', 0.05)
                        )
                        db.add(category)
                        db.flush()

                    purchase_date_str = item.get('purchase_date')
                    if isinstance(purchase_date_str, str):
                        purchase_date = datetime.strptime(purchase_date_str, '%Y-%m-%d').date()
                    else:
                        purchase_date = purchase_date_str or date.today()

                    asset_code = ProcurementService.generate_asset_code(category_code, purchase_date)
                    while db.query(Asset).filter(Asset.asset_code == asset_code).first():
                        asset_code = ProcurementService.generate_asset_code(category_code, purchase_date)

                    location_id = ProcurementService.allocate_location(category.id, db)

                    asset = Asset(
                        asset_code=asset_code,
                        asset_name=item.get('asset_name', category.category_name),
                        category_id=category.id,
                        specification=item.get('specification'),
                        brand=item.get('brand'),
                        model=item.get('model'),
                        serial_number=item.get('serial_number'),
                        purchase_order_no=item.get('purchase_order_no'),
                        purchase_date=purchase_date,
                        purchase_price=item.get('purchase_price', 0),
                        supplier=item.get('supplier'),
                        useful_life_years=item.get('useful_life_years', category.useful_life_years),
                        residual_value_rate=item.get('residual_value_rate', category.residual_value_rate),
                        location_id=location_id,
                        status='in_stock'
                    )
                    db.add(asset)
                    db.flush()

                    qr_path = ProcurementService.generate_qr_code(asset_code, asset.id)
                    if qr_path:
                        asset.qr_code_path = qr_path

                    if location_id:
                        location = db.query(StorageLocation).filter(StorageLocation.id == location_id).first()
                        if location:
                            location.current_count += 1

                    created_assets.append({
                        'asset_code': asset_code,
                        'asset_name': asset.asset_name,
                        'qr_code_path': qr_path,
                        'location_id': location_id
                    })

                    OperationLogService.log(
                        operation_type='asset_inbound',
                        operation_module='procurement',
                        asset_id=asset.id,
                        asset_code=asset_code,
                        asset_name=asset.asset_name,
                        operation_detail=f'采购入库，采购单号：{asset.purchase_order_no}',
                        db=db
                    )

                    success_count += 1
                except Exception as e:
                    failed_count += 1
                    failed_items.append({
                        'item': item,
                        'error': str(e)
                    })
                    logger.error(f"Failed to process procurement item: {str(e)}")
                    db.rollback()
                    continue

            db.commit()
            logger.info(f"Procurement processing completed: success={success_count}, failed={failed_count}")

            return {
                'success': True,
                'success_count': success_count,
                'failed_count': failed_count,
                'created_assets': created_assets,
                'failed_items': failed_items
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Procurement processing error: {str(e)}")
            return {
                'success': False,
                'error': str(e),
                'success_count': success_count,
                'failed_count': failed_count
            }
        finally:
            db.close()
