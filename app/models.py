import uuid
from datetime import datetime, date
from sqlalchemy import (
    Column, Integer, String, Float, Date, DateTime, Boolean,
    ForeignKey, Text, Index, UniqueConstraint
)
from sqlalchemy.orm import relationship
from .database import Base


def generate_id():
    return str(uuid.uuid4())


class Department(Base):
    __tablename__ = 'departments'

    id = Column(String(36), primary_key=True, default=generate_id)
    dept_code = Column(String(50), unique=True, nullable=False, index=True)
    dept_name = Column(String(200), nullable=False)
    parent_id = Column(String(36), ForeignKey('departments.id'), nullable=True)
    manager_id = Column(String(36), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    parent = relationship('Department', remote_side=[id], backref='children')

    __table_args__ = (
        Index('idx_dept_code_name', 'dept_code', 'dept_name'),
    )


class Employee(Base):
    __tablename__ = 'employees'

    id = Column(String(36), primary_key=True, default=generate_id)
    emp_code = Column(String(50), unique=True, nullable=False, index=True)
    emp_name = Column(String(100), nullable=False)
    department_id = Column(String(36), ForeignKey('departments.id'), nullable=False)
    position = Column(String(100), nullable=True)
    email = Column(String(200), nullable=True)
    phone = Column(String(50), nullable=True)
    is_active = Column(Boolean, default=True)
    role = Column(String(50), default='employee')
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    department = relationship('Department', backref='employees')


class StorageLocation(Base):
    __tablename__ = 'storage_locations'

    id = Column(String(36), primary_key=True, default=generate_id)
    location_code = Column(String(50), unique=True, nullable=False, index=True)
    location_name = Column(String(200), nullable=False)
    area = Column(String(100), nullable=True)
    building = Column(String(100), nullable=True)
    floor = Column(String(50), nullable=True)
    room = Column(String(50), nullable=True)
    capacity = Column(Integer, default=1000)
    current_count = Column(Integer, default=0)
    manager_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AssetCategory(Base):
    __tablename__ = 'asset_categories'

    id = Column(String(36), primary_key=True, default=generate_id)
    category_code = Column(String(50), unique=True, nullable=False, index=True)
    category_name = Column(String(200), nullable=False)
    parent_id = Column(String(36), ForeignKey('asset_categories.id'), nullable=True)
    useful_life_years = Column(Integer, nullable=False, default=5)
    residual_value_rate = Column(Float, default=0.05)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    parent = relationship('AssetCategory', remote_side=[id], backref='children')


class Asset(Base):
    __tablename__ = 'assets'

    id = Column(String(36), primary_key=True, default=generate_id)
    asset_code = Column(String(50), unique=True, nullable=False, index=True)
    asset_name = Column(String(200), nullable=False)
    category_id = Column(String(36), ForeignKey('asset_categories.id'), nullable=False)
    specification = Column(String(500), nullable=True)
    brand = Column(String(100), nullable=True)
    model = Column(String(100), nullable=True)
    serial_number = Column(String(100), nullable=True, index=True)
    purchase_order_no = Column(String(100), nullable=True, index=True)
    purchase_date = Column(Date, nullable=False)
    purchase_price = Column(Float, nullable=False)
    currency = Column(String(10), default='CNY')
    supplier = Column(String(200), nullable=True)
    useful_life_years = Column(Integer, nullable=False)
    residual_value_rate = Column(Float, default=0.05)
    location_id = Column(String(36), ForeignKey('storage_locations.id'), nullable=True)
    department_id = Column(String(36), ForeignKey('departments.id'), nullable=True)
    user_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    status = Column(String(50), default='in_stock', index=True)
    qr_code_path = Column(String(500), nullable=True)
    is_idle = Column(Boolean, default=False)
    idle_since = Column(Date, nullable=True)
    scrap_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.now, index=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    category = relationship('AssetCategory', backref='assets')
    location = relationship('StorageLocation', backref='assets')
    department = relationship('Department', backref='assets')
    user = relationship('Employee', foreign_keys=[user_id], backref='using_assets')

    __table_args__ = (
        Index('idx_asset_status_location', 'status', 'location_id'),
        Index('idx_asset_department_status', 'department_id', 'status'),
        Index('idx_asset_purchase_date', 'purchase_date'),
    )


class Requisition(Base):
    __tablename__ = 'requisitions'

    id = Column(String(36), primary_key=True, default=generate_id)
    requisition_no = Column(String(50), unique=True, nullable=False, index=True)
    applicant_id = Column(String(36), ForeignKey('employees.id'), nullable=False)
    asset_id = Column(String(36), ForeignKey('assets.id'), nullable=False)
    purpose = Column(String(500), nullable=True)
    expected_return_date = Column(Date, nullable=True)
    status = Column(String(50), default='pending', index=True)
    reviewer_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    review_comment = Column(String(500), nullable=True)
    review_date = Column(DateTime, nullable=True)
    received_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    applicant = relationship('Employee', foreign_keys=[applicant_id])
    asset = relationship('Asset', backref='requisitions')


class Transfer(Base):
    __tablename__ = 'transfers'

    id = Column(String(36), primary_key=True, default=generate_id)
    transfer_no = Column(String(50), unique=True, nullable=False, index=True)
    asset_id = Column(String(36), ForeignKey('assets.id'), nullable=False)
    from_department_id = Column(String(36), ForeignKey('departments.id'), nullable=False)
    to_department_id = Column(String(36), ForeignKey('departments.id'), nullable=False)
    from_location_id = Column(String(36), ForeignKey('storage_locations.id'), nullable=True)
    to_location_id = Column(String(36), ForeignKey('storage_locations.id'), nullable=True)
    from_user_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    to_user_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    applicant_id = Column(String(36), ForeignKey('employees.id'), nullable=False)
    reason = Column(String(500), nullable=True)
    status = Column(String(50), default='pending_src_dept', index=True)
    src_dept_approver_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    src_dept_approve_date = Column(DateTime, nullable=True)
    src_dept_comment = Column(String(500), nullable=True)
    dest_dept_approver_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    dest_dept_approve_date = Column(DateTime, nullable=True)
    dest_dept_comment = Column(String(500), nullable=True)
    effective_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    asset = relationship('Asset', backref='transfers')
    from_department = relationship('Department', foreign_keys=[from_department_id])
    to_department = relationship('Department', foreign_keys=[to_department_id])


class DepreciationRecord(Base):
    __tablename__ = 'depreciation_records'

    id = Column(String(36), primary_key=True, default=generate_id)
    asset_id = Column(String(36), ForeignKey('assets.id'), nullable=False, index=True)
    period = Column(String(7), nullable=False, index=True)
    depreciation_date = Column(Date, nullable=False, index=True)
    original_value = Column(Float, nullable=False)
    monthly_depreciation = Column(Float, nullable=False)
    accumulated_depreciation = Column(Float, nullable=False)
    net_value = Column(Float, nullable=False)
    depreciation_method = Column(String(50), default='straight_line')
    created_at = Column(DateTime, default=datetime.now)

    asset = relationship('Asset', backref='depreciation_records')

    __table_args__ = (
        UniqueConstraint('asset_id', 'depreciation_date', name='uq_asset_depreciation_date'),
        Index('idx_depreciation_period', 'period'),
    )


class InventoryTask(Base):
    __tablename__ = 'inventory_tasks'

    id = Column(String(36), primary_key=True, default=generate_id)
    task_no = Column(String(50), unique=True, nullable=False, index=True)
    task_name = Column(String(200), nullable=False)
    inventory_month = Column(String(7), nullable=False, index=True)
    location_id = Column(String(36), ForeignKey('storage_locations.id'), nullable=False)
    assignee_id = Column(String(36), ForeignKey('employees.id'), nullable=False)
    status = Column(String(50), default='pending', index=True)
    total_count = Column(Integer, default=0)
    scanned_count = Column(Integer, default=0)
    matched_count = Column(Integer, default=0)
    surplus_count = Column(Integer, default=0)
    deficit_count = Column(Integer, default=0)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=True)
    completed_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    location = relationship('StorageLocation', backref='inventory_tasks')
    assignee = relationship('Employee', backref='inventory_tasks')


class InventoryRecord(Base):
    __tablename__ = 'inventory_records'

    id = Column(String(36), primary_key=True, default=generate_id)
    task_id = Column(String(36), ForeignKey('inventory_tasks.id'), nullable=False, index=True)
    asset_id = Column(String(36), ForeignKey('assets.id'), nullable=True, index=True)
    scanned_code = Column(String(100), nullable=False, index=True)
    expected_location_id = Column(String(36), ForeignKey('storage_locations.id'), nullable=True)
    actual_location_id = Column(String(36), ForeignKey('storage_locations.id'), nullable=True)
    result = Column(String(50), nullable=False, index=True)
    remark = Column(String(500), nullable=True)
    scanner_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    scan_time = Column(DateTime, default=datetime.now)
    created_at = Column(DateTime, default=datetime.now)

    task = relationship('InventoryTask', backref='records')
    asset = relationship('Asset', backref='inventory_records')


class InventoryDifference(Base):
    __tablename__ = 'inventory_differences'

    id = Column(String(36), primary_key=True, default=generate_id)
    task_id = Column(String(36), ForeignKey('inventory_tasks.id'), nullable=False, index=True)
    difference_type = Column(String(20), nullable=False, index=True)
    asset_id = Column(String(36), ForeignKey('assets.id'), nullable=True)
    asset_code = Column(String(50), nullable=True)
    asset_name = Column(String(200), nullable=True)
    expected_location = Column(String(200), nullable=True)
    actual_location = Column(String(200), nullable=True)
    status = Column(String(50), default='pending', index=True)
    approver_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    approve_date = Column(DateTime, nullable=True)
    approve_comment = Column(String(500), nullable=True)
    handler_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    handle_date = Column(Date, nullable=True)
    handle_result = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    task = relationship('InventoryTask', backref='differences')
    asset = relationship('Asset', backref='inventory_differences')


class ScrapApplication(Base):
    __tablename__ = 'scrap_applications'

    id = Column(String(36), primary_key=True, default=generate_id)
    scrap_no = Column(String(50), unique=True, nullable=False, index=True)
    asset_id = Column(String(36), ForeignKey('assets.id'), nullable=False)
    applicant_id = Column(String(36), ForeignKey('employees.id'), nullable=False)
    reason = Column(String(1000), nullable=False)
    net_value = Column(Float, nullable=False)
    status = Column(String(50), default='pending_admin', index=True)
    admin_approver_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    admin_approve_date = Column(DateTime, nullable=True)
    admin_comment = Column(String(500), nullable=True)
    dept_approver_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    dept_approve_date = Column(DateTime, nullable=True)
    dept_comment = Column(String(500), nullable=True)
    finance_approver_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    finance_approve_date = Column(DateTime, nullable=True)
    finance_comment = Column(String(500), nullable=True)
    approved_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    asset = relationship('Asset', backref='scrap_applications')
    applicant = relationship('Employee', foreign_keys=[applicant_id])


class QuarterlyReport(Base):
    __tablename__ = 'quarterly_reports'

    id = Column(String(36), primary_key=True, default=generate_id)
    report_no = Column(String(50), unique=True, nullable=False, index=True)
    quarter = Column(String(10), nullable=False, index=True)
    year = Column(Integer, nullable=False)
    quarter_num = Column(Integer, nullable=False)
    total_assets = Column(Integer, default=0)
    total_value = Column(Float, default=0.0)
    utilization_rate = Column(Float, default=0.0)
    scrap_rate = Column(Float, default=0.0)
    idle_rate = Column(Float, default=0.0)
    category_stats = Column(Text, nullable=True)
    department_stats = Column(Text, nullable=True)
    pdf_path = Column(String(500), nullable=True)
    excel_path = Column(String(500), nullable=True)
    generated_by = Column(String(36), nullable=True)
    generated_at = Column(DateTime, default=datetime.now)


class IdleAlert(Base):
    __tablename__ = 'idle_alerts'

    id = Column(String(36), primary_key=True, default=generate_id)
    alert_no = Column(String(50), unique=True, nullable=False, index=True)
    category_id = Column(String(36), ForeignKey('asset_categories.id'), nullable=False)
    category_name = Column(String(200), nullable=False)
    month = Column(String(7), nullable=False, index=True)
    idle_rate = Column(Float, nullable=False)
    consecutive_months = Column(Integer, default=1)
    idle_count = Column(Integer, default=0)
    total_count = Column(Integer, default=0)
    status = Column(String(50), default='new', index=True)
    suggestion = Column(String(1000), nullable=True)
    handler_id = Column(String(36), ForeignKey('employees.id'), nullable=True)
    handle_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    category = relationship('AssetCategory', backref='idle_alerts')


class OperationLog(Base):
    __tablename__ = 'operation_logs'

    id = Column(String(36), primary_key=True, default=generate_id)
    operation_type = Column(String(50), nullable=False, index=True)
    operation_module = Column(String(50), nullable=False, index=True)
    asset_id = Column(String(36), ForeignKey('assets.id'), nullable=True, index=True)
    asset_code = Column(String(50), nullable=True, index=True)
    asset_name = Column(String(200), nullable=True)
    operator_id = Column(String(36), nullable=True, index=True)
    operator_name = Column(String(100), nullable=True)
    operation_detail = Column(Text, nullable=True)
    ip_address = Column(String(50), nullable=True)
    status = Column(String(50), default='success')
    error_message = Column(String(1000), nullable=True)
    created_at = Column(DateTime, default=datetime.now, index=True)

    __table_args__ = (
        Index('idx_log_created_type', 'created_at', 'operation_type'),
        Index('idx_log_asset_created', 'asset_id', 'created_at'),
    )
