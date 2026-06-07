import os
import json
import random
from datetime import datetime, date
from dateutil.relativedelta import relativedelta
from typing import Dict, List, Optional
from .database import SessionLocal, config
from .models import (
    Asset, QuarterlyReport, IdleAlert, AssetCategory, Department,
    StorageLocation, DepreciationRecord, ScrapApplication
)
from .utils import (
    get_logger, ensure_directories, format_amount,
    get_quarter, get_period_str
)
from .operation_log import OperationLogService
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph,
    Spacer, PageBreak
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

logger = get_logger('report')


class ReportService:

    @staticmethod
    def generate_report_no() -> str:
        now = datetime.now()
        return f"RPT{now.strftime('%Y%m%d%H%M%S')}{random.randint(1000, 9999)}"

    @staticmethod
    def calculate_statistics(year: int, quarter_num: int, db) -> Dict:
        """计算季度统计数据"""
        start_month = (quarter_num - 1) * 3 + 1
        start_date = date(year, start_month, 1)
        if quarter_num == 4:
            end_date = date(year, 12, 31)
        else:
            end_month = quarter_num * 3
            end_date = date(year, end_month + 1, 1) - relativedelta(days=1)

        total_assets = db.query(Asset).filter(
            Asset.created_at <= datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59)
        ).count()

        total_value_q = db.query(Asset).filter(
            Asset.created_at <= datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59)
        ).all()
        total_value = sum(a.purchase_price for a in total_value_q)

        in_use_count = db.query(Asset).filter(
            Asset.status == 'in_use'
        ).count()
        utilization_rate = round(in_use_count / total_assets, 4) if total_assets > 0 else 0.0

        scrapped_count = db.query(Asset).filter(
            Asset.status == 'scrapped',
            Asset.scrap_date >= start_date,
            Asset.scrap_date <= end_date
        ).count()
        active_total = total_assets - db.query(Asset).filter(Asset.status == 'scrapped').count()
        scrap_rate = round(scrapped_count / active_total, 4) if active_total > 0 else 0.0

        idle_count = db.query(Asset).filter(
            Asset.status == 'in_stock',
            Asset.is_idle == True
        ).count()
        idle_rate = round(idle_count / active_total, 4) if active_total > 0 else 0.0

        category_stats = {}
        categories = db.query(AssetCategory).all()
        for cat in categories:
            cat_assets = db.query(Asset).filter(Asset.category_id == cat.id).all()
            cat_total = len(cat_assets)
            cat_in_use = sum(1 for a in cat_assets if a.status == 'in_use')
            cat_idle = sum(1 for a in cat_assets if a.status == 'in_stock' and a.is_idle)
            cat_scrapped = sum(1 for a in cat_assets if a.status == 'scrapped')
            cat_value = sum(a.purchase_price for a in cat_assets)
            category_stats[cat.category_code] = {
                'category_name': cat.category_name,
                'total': cat_total,
                'in_use': cat_in_use,
                'idle': cat_idle,
                'scrapped': cat_scrapped,
                'utilization_rate': round(cat_in_use / cat_total, 4) if cat_total > 0 else 0,
                'idle_rate': round(cat_idle / (cat_total - cat_scrapped), 4) if (cat_total - cat_scrapped) > 0 else 0,
                'total_value': cat_value
            }

        department_stats = {}
        departments = db.query(Department).all()
        for dept in departments:
            dept_assets = db.query(Asset).filter(Asset.department_id == dept.id).all()
            dept_total = len(dept_assets)
            dept_in_use = sum(1 for a in dept_assets if a.status == 'in_use')
            dept_value = sum(a.purchase_price for a in dept_assets)
            department_stats[dept.dept_code] = {
                'department_name': dept.dept_name,
                'total': dept_total,
                'in_use': dept_in_use,
                'utilization_rate': round(dept_in_use / dept_total, 4) if dept_total > 0 else 0,
                'total_value': dept_value
            }

        return {
            'total_assets': total_assets,
            'total_value': total_value,
            'utilization_rate': utilization_rate,
            'scrap_rate': scrap_rate,
            'idle_rate': idle_rate,
            'category_stats': category_stats,
            'department_stats': department_stats,
            'period_start': str(start_date),
            'period_end': str(end_date)
        }

    @staticmethod
    def generate_quarterly_report(year: int = None, quarter_num: int = None) -> Dict:
        """生成季度报告"""
        if year is None or quarter_num is None:
            now = datetime.now()
            last_q = now - relativedelta(months=3)
            year, quarter_num, _ = get_quarter(last_q)

        quarter = f"{year}Q{quarter_num}"
        db = SessionLocal()
        try:
            existing = db.query(QuarterlyReport).filter(
                QuarterlyReport.year == year,
                QuarterlyReport.quarter_num == quarter_num
            ).first()
            if existing:
                logger.warning(f"Quarterly report {quarter} already exists")
                return {
                    'success': True,
                    'report_no': existing.report_no,
                    'exists': True,
                    'pdf_path': existing.pdf_path,
                    'excel_path': existing.excel_path
                }

            stats = ReportService.calculate_statistics(year, quarter_num, db)

            report = QuarterlyReport(
                report_no=ReportService.generate_report_no(),
                quarter=quarter,
                year=year,
                quarter_num=quarter_num,
                total_assets=stats['total_assets'],
                total_value=stats['total_value'],
                utilization_rate=stats['utilization_rate'],
                scrap_rate=stats['scrap_rate'],
                idle_rate=stats['idle_rate'],
                category_stats=json.dumps(stats['category_stats'], ensure_ascii=False),
                department_stats=json.dumps(stats['department_stats'], ensure_ascii=False)
            )
            db.add(report)
            db.flush()

            excel_path = ReportService._export_excel(report, stats)
            pdf_path = ReportService._export_pdf(report, stats)

            if excel_path:
                report.excel_path = excel_path
            if pdf_path:
                report.pdf_path = pdf_path

            db.commit()

            OperationLogService.log(
                operation_type='generate_quarterly_report',
                operation_module='report',
                operation_detail=f'生成季度报告{report.report_no}（{quarter}）',
                db=db
            )

            logger.info(f"Quarterly report generated: {report.report_no}")
            return {
                'success': True,
                'report_no': report.report_no,
                'quarter': quarter,
                'total_assets': stats['total_assets'],
                'total_value': stats['total_value'],
                'utilization_rate': stats['utilization_rate'],
                'scrap_rate': stats['scrap_rate'],
                'idle_rate': stats['idle_rate'],
                'pdf_path': pdf_path,
                'excel_path': excel_path
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Generate quarterly report failed: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def _export_excel(report: QuarterlyReport, stats: Dict) -> Optional[str]:
        try:
            ensure_directories()
            reports_dir = config.get('storage', {}).get('reports_dir', './data/reports')
            if not os.path.isabs(reports_dir):
                reports_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', reports_dir)

            output_path = os.path.join(reports_dir, f'季度资产统计报告_{report.quarter}.xlsx')

            wb = Workbook()
            ws = wb.active
            ws.title = '总览'

            ws['A1'] = f'固定资产季度统计报告 - {report.quarter}'
            ws['A1'].font = Font(bold=True, size=18)
            ws.merge_cells('A1:F1')

            ws['A3'] = '统计期间'
            ws['B3'] = f"{stats['period_start']} 至 {stats['period_end']}"
            ws['A4'] = '报告编号'
            ws['B4'] = report.report_no
            ws['A5'] = '生成时间'
            ws['B5'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

            headers = ['指标名称', '数值']
            header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            header_font = Font(bold=True, color='FFFFFF', size=11)

            ws['A7'] = '核心指标'
            ws['A7'].font = Font(bold=True, size=14)
            for col_idx, header in enumerate(headers, 1):
                cell = ws.cell(row=8, column=col_idx, value=header)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal='center')

            summary_data = [
                ['资产总数', stats['total_assets']],
                ['资产总价值（元）', format_amount(stats['total_value'])],
                ['利用率', f"{stats['utilization_rate'] * 100:.2f}%"],
                ['报废率', f"{stats['scrap_rate'] * 100:.2f}%"],
                ['闲置率', f"{stats['idle_rate'] * 100:.2f}%"]
            ]
            for row_idx, row_data in enumerate(summary_data, 9):
                for col_idx, val in enumerate(row_data, 1):
                    cell = ws.cell(row=row_idx, column=col_idx, value=val)
                    cell.alignment = Alignment(horizontal='center')

            ws2 = wb.create_sheet('分类统计')
            cat_headers = ['类别编码', '类别名称', '总数', '在用', '闲置', '报废',
                           '利用率', '闲置率', '总价值（元）']
            for col_idx, header in enumerate(cat_headers, 1):
                cell = ws2.cell(row=1, column=col_idx, value=header)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal='center')

            category_stats = stats['category_stats']
            for row_idx, (code, data) in enumerate(category_stats.items(), 2):
                values = [
                    code, data['category_name'], data['total'], data['in_use'],
                    data['idle'], data['scrapped'],
                    f"{data['utilization_rate'] * 100:.2f}%",
                    f"{data['idle_rate'] * 100:.2f}%",
                    format_amount(data['total_value'])
                ]
                for col_idx, val in enumerate(values, 1):
                    cell = ws2.cell(row=row_idx, column=col_idx, value=val)
                    cell.alignment = Alignment(horizontal='center')

            ws3 = wb.create_sheet('部门统计')
            dept_headers = ['部门编码', '部门名称', '资产总数', '在用数量', '利用率', '总价值（元）']
            for col_idx, header in enumerate(dept_headers, 1):
                cell = ws3.cell(row=1, column=col_idx, value=header)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal='center')

            department_stats = stats['department_stats']
            for row_idx, (code, data) in enumerate(department_stats.items(), 2):
                values = [
                    code, data['department_name'], data['total'],
                    data['in_use'], f"{data['utilization_rate'] * 100:.2f}%",
                    format_amount(data['total_value'])
                ]
                for col_idx, val in enumerate(values, 1):
                    cell = ws3.cell(row=row_idx, column=col_idx, value=val)
                    cell.alignment = Alignment(horizontal='center')

            for sheet in [ws, ws2, ws3]:
                for col in range(1, sheet.max_column + 1):
                    sheet.column_dimensions[get_column_letter(col)].width = 18

            wb.save(output_path)
            return output_path
        except Exception as e:
            logger.error(f"Export Excel failed: {str(e)}")
            return None

    @staticmethod
    def _export_pdf(report: QuarterlyReport, stats: Dict) -> Optional[str]:
        try:
            ensure_directories()
            reports_dir = config.get('storage', {}).get('reports_dir', './data/reports')
            if not os.path.isabs(reports_dir):
                reports_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', reports_dir)

            output_path = os.path.join(reports_dir, f'季度资产统计报告_{report.quarter}.pdf')

            doc = SimpleDocTemplate(
                output_path,
                pagesize=landscape(A4),
                rightMargin=2 * cm,
                leftMargin=2 * cm,
                topMargin=2 * cm,
                bottomMargin=2 * cm
            )

            styles = getSampleStyleSheet()
            title_style = ParagraphStyle(
                'CustomTitle',
                parent=styles['Heading1'],
                fontSize=20,
                alignment=1,
                spaceAfter=20
            )
            normal_style = styles['Normal']

            story = []
            story.append(Paragraph(f'固定资产季度统计报告 - {report.quarter}', title_style))
            story.append(Paragraph(
                f"统计期间：{stats['period_start']} 至 {stats['period_end']}　　"
                f"报告编号：{report.report_no}　　"
                f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                normal_style
            ))
            story.append(Spacer(1, 0.5 * cm))

            summary_data = [
                ['指标', '数值'],
                ['资产总数', str(stats['total_assets'])],
                ['资产总价值（元）', format_amount(stats['total_value'])],
                ['利用率', f"{stats['utilization_rate'] * 100:.2f}%"],
                ['报废率', f"{stats['scrap_rate'] * 100:.2f}%"],
                ['闲置率', f"{stats['idle_rate'] * 100:.2f}%"]
            ]
            summary_table = Table(summary_data, colWidths=[6 * cm, 6 * cm])
            summary_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#4472C4')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
                ('FONTSIZE', (0, 0), (-1, -1), 10),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 8),
            ]))
            story.append(summary_table)
            story.append(Spacer(1, 0.8 * cm))

            story.append(Paragraph('分类统计', styles['Heading2']))
            cat_headers = ['类别', '总数', '在用', '闲置', '报废', '利用率', '闲置率', '总价值']
            cat_rows = [cat_headers]
            for code, data in stats['category_stats'].items():
                cat_rows.append([
                    data['category_name'], str(data['total']), str(data['in_use']),
                    str(data['idle']), str(data['scrapped']),
                    f"{data['utilization_rate'] * 100:.2f}%",
                    f"{data['idle_rate'] * 100:.2f}%",
                    format_amount(data['total_value'])
                ])

            cat_table = Table(cat_rows, colWidths=[3.5 * cm, 1.8 * cm, 1.8 * cm, 1.8 * cm,
                                                   1.8 * cm, 2.5 * cm, 2.5 * cm, 3 * cm])
            cat_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#4472C4')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
                ('FONTSIZE', (0, 0), (-1, -1), 9),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                ('TOPPADDING', (0, 0), (-1, -1), 5),
            ]))
            story.append(cat_table)
            story.append(PageBreak())

            story.append(Paragraph('部门统计', styles['Heading2']))
            dept_headers = ['部门', '资产总数', '在用数量', '利用率', '总价值']
            dept_rows = [dept_headers]
            for code, data in stats['department_stats'].items():
                dept_rows.append([
                    data['department_name'], str(data['total']), str(data['in_use']),
                    f"{data['utilization_rate'] * 100:.2f}%",
                    format_amount(data['total_value'])
                ])

            dept_table = Table(dept_rows, colWidths=[5 * cm, 3 * cm, 3 * cm, 3 * cm, 4 * cm])
            dept_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#4472C4')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
                ('FONTSIZE', (0, 0), (-1, -1), 10),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 8),
            ]))
            story.append(dept_table)

            doc.build(story)
            return output_path
        except Exception as e:
            logger.error(f"Export PDF failed: {str(e)}")
            return None


class IdleAlertService:

    @staticmethod
    def generate_alert_no() -> str:
        now = datetime.now()
        return f"ALT{now.strftime('%Y%m%d%H%M%S')}{random.randint(1000, 9999)}"

    @staticmethod
    def check_idle_rates_and_alert() -> Dict:
        """检查各类别闲置率，连续两月超阈值则发起调配建议"""
        db = SessionLocal()
        alerts_created = 0
        alerts = []

        try:
            threshold = config.get('alert', {}).get('idle_rate_threshold', 0.30)
            consecutive_months_required = config.get('alert', {}).get('consecutive_months', 2)

            today = date.today()
            current_month = get_period_str(today)
            last_month = get_period_str(today - relativedelta(months=1))

            categories = db.query(AssetCategory).all()

            for cat in categories:
                try:
                    cat_assets = db.query(Asset).filter(
                        Asset.category_id == cat.id,
                        Asset.status.notin_(['scrapped', 'scrapping'])
                    ).all()
                    total_count = len(cat_assets)
                    if total_count == 0:
                        continue

                    idle_count = sum(1 for a in cat_assets if a.status == 'in_stock' and a.is_idle)
                    idle_rate = round(idle_count / total_count, 4)

                    if idle_rate > threshold:
                        last_alert = db.query(IdleAlert).filter(
                            IdleAlert.category_id == cat.id
                        ).order_by(IdleAlert.created_at.desc()).first()

                        consecutive = 1
                        if last_alert and last_alert.month == last_month:
                            consecutive = last_alert.consecutive_months + 1

                        alert = IdleAlert(
                            alert_no=IdleAlertService.generate_alert_no(),
                            category_id=cat.id,
                            category_name=cat.category_name,
                            month=current_month,
                            idle_rate=idle_rate,
                            consecutive_months=consecutive,
                            idle_count=idle_count,
                            total_count=total_count,
                            status='new'
                        )

                        if consecutive >= consecutive_months_required:
                            suggestion = (
                                f"【调配建议】{cat.category_name}类资产已连续{consecutive}个月"
                                f"闲置率达{idle_rate * 100:.2f}%（闲置{idle_count}台/总{total_count}台），"
                                f"超过阈值{threshold * 100:.0f}%。"
                                f"建议：1.梳理闲置资产清单并公示；2.评估跨部门调配可行性；"
                                f"3.对长期闲置资产启动报废评估流程；4.优化采购计划减少冗余采购。"
                            )
                            alert.suggestion = suggestion
                            alert.status = 'alert'

                            OperationLogService.log(
                                operation_type='idle_alert',
                                operation_module='alert',
                                operation_detail=f'{cat.category_name}闲置率预警：{idle_rate * 100:.2f}%，'
                                                 f'连续{consecutive}个月超阈值',
                                db=db
                            )
                            alerts_created += 1
                            alerts.append({
                                'category': cat.category_name,
                                'idle_rate': idle_rate,
                                'consecutive': consecutive,
                                'suggestion': suggestion
                            })

                        db.add(alert)

                except Exception as e:
                    logger.error(f"Check idle rate for category {cat.id} failed: {str(e)}")
                    continue

            db.commit()
            logger.info(f"Idle alert check completed: {alerts_created} alerts created")
            return {
                'success': True,
                'alerts_created': alerts_created,
                'alerts': alerts
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Check idle rates failed: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def mark_alert_handled(alert_id: str, handler_id: str, handle_result: str = None) -> Dict:
        db = SessionLocal()
        try:
            alert = db.query(IdleAlert).filter(IdleAlert.id == alert_id).first()
            if not alert:
                return {'success': False, 'error': '预警不存在'}

            alert.status = 'handled'
            alert.handler_id = handler_id
            alert.handle_date = date.today()

            OperationLogService.log(
                operation_type='handle_idle_alert',
                operation_module='alert',
                operator_id=handler_id,
                operation_detail=f'处理闲置预警{alert.alert_no}，结果：{handle_result or "已处理"}',
                db=db
            )

            db.commit()
            return {'success': True}
        except Exception as e:
            db.rollback()
            return {'success': False, 'error': str(e)}
        finally:
            db.close()
