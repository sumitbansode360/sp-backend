#sp_master/management/commands/seed_sample_data.py
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from sp_master.models import Branch, SalesPerson, BranchMapping
from datetime import date, timedelta
from django.utils import timezone

User = get_user_model()


class Command(BaseCommand):
    help = 'Seed sample data for branches, sales persons, and branch mappings'

    def handle(self, *args, **options):
        # Get or create a user for created_by/updated_by
        user, _ = User.objects.get_or_create(
            username='testuser',
            defaults={
                'email': 'test@example.com',
                'is_staff': True
            }
        )
        user.set_password('testpass123')
        user.save()

        self.stdout.write('Seeding Branches...')
        branches_data = [
            {'branch_name': 'Main Branch', 'branch_code': 'MB001', 'is_active': True},
            {'branch_name': 'North Branch', 'branch_code': 'NB001', 'is_active': True},
            {'branch_name': 'South Branch', 'branch_code': 'SB001', 'is_active': True},
            {'branch_name': 'East Branch', 'branch_code': 'EB001', 'is_active': True},
            {'branch_name': 'West Branch', 'branch_code': 'WB001', 'is_active': True},
        ]

        branches = []
        for branch_data in branches_data:
            branch, created = Branch.objects.get_or_create(
                branch_name=branch_data['branch_name'],
                defaults={
                    'branch_code': branch_data['branch_code'],
                    'is_active': branch_data['is_active'],
                    'created_by': user
                }
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f'  Created branch: {branch.branch_name}'))
            else:
                self.stdout.write(self.style.HTTP_INFO(f'  Branch already exists: {branch.branch_name}'))
            branches.append(branch)

        self.stdout.write('Seeding Sales Persons...')
        sp_data = [
            {
                'sp_unique_id': 'SP001',
                'sp_name': 'Rahul Sharma',
                'irdai_urn': 'IRDAI123456789',
                'mobile_number': '9876543210',
                'email_id': 'rahul.sharma@example.com',
                'pan_number': 'ABCDE1234F',
                'aadhaar_number': '123456789012',
                'status': 'Active',
                'certificate_expiry_date': date.today() + timedelta(days=365),
                'effective_date': date.today() - timedelta(days=180),
                'branches': ['Main Branch', 'North Branch']
            },
            {
                'sp_unique_id': 'SP002',
                'sp_name': 'Priya Patel',
                'irdai_urn': 'IRDAI987654321',
                'mobile_number': '9876543211',
                'email_id': 'priya.patel@example.com',
                'pan_number': 'FGHIJ5678K',
                'aadhaar_number': '234567890123',
                'status': 'Active',
                'certificate_expiry_date': date.today() + timedelta(days=400),
                'effective_date': date.today() - timedelta(days=90),
                'branches': ['South Branch']
            },
            {
                'sp_unique_id': 'SP003',
                'sp_name': 'Amit Kumar',
                'irdai_urn': 'IRDAI456789123',
                'mobile_number': '9876543212',
                'email_id': 'amit.kumar@example.com',
                'pan_number': 'KLMNO9012P',
                'aadhaar_number': '345678901234',
                'status': 'Active',
                'certificate_expiry_date': date.today() + timedelta(days=200),
                'effective_date': date.today() - timedelta(days=60),
                'branches': ['East Branch', 'West Branch']
            },
            {
                'sp_unique_id': 'SP004',
                'sp_name': 'Sneha Reddy',
                'irdai_urn': 'IRDAI789123456',
                'mobile_number': '9876543213',
                'email_id': 'sneha.reddy@example.com',
                'pan_number': 'QRSTU3456V',
                'aadhaar_number': '456789012345',
                'status': 'Inactive',
                'certificate_expiry_date': date.today() + timedelta(days=100),
                'effective_date': date.today() - timedelta(days=30),
                'branches': ['Main Branch']
            },
            {
                'sp_unique_id': 'SP005',
                'sp_name': 'Vikram Singh',
                'irdai_urn': 'IRDAI321654987',
                'mobile_number': '9876543214',
                'email_id': 'vikram.singh@example.com',
                'pan_number': 'WXYZA7890B',
                'aadhaar_number': '567890123456',
                'status': 'Active',
                'certificate_expiry_date': date.today() + timedelta(days=500),
                'effective_date': date.today() - timedelta(days=365),
                'branches': ['North Branch', 'South Branch', 'East Branch']
            },
        ]

        for sp_info in sp_data:
            branch_names = sp_info.pop('branches')
            sp_unique_id = sp_info['sp_unique_id']
            
            # Check if SP already exists by SP Unique ID
            sp, created = SalesPerson.objects.get_or_create(
                sp_unique_id=sp_unique_id,
                defaults={
                    **sp_info,
                    'created_by': user
                }
            )
            
            if created:
                self.stdout.write(self.style.SUCCESS(f'  Created SP: {sp.sp_name}'))
            else:
                self.stdout.write(self.style.HTTP_INFO(f'  SP already exists: {sp.sp_name}'))
                # Update if not created
                for key, value in sp_info.items():
                    setattr(sp, key, value)
                sp.updated_by = user
                sp.save()

            # Create branch mappings
            for branch_name in branch_names:
                branch = Branch.objects.get(branch_name=branch_name)
                mapping, created = BranchMapping.objects.get_or_create(
                    salesperson=sp,
                    branch=branch,
                    defaults={
                        'effective_from': sp.effective_date,
                        'status': 'Active' if sp.status == 'Active' else 'Inactive'
                    }
                )
                if created:
                    self.stdout.write(self.style.SUCCESS(f'    Mapped {sp.sp_name} to {branch_name}'))
                else:
                    self.stdout.write(self.style.HTTP_INFO(f'    Mapping already exists: {sp.sp_name} -> {branch_name}'))

        self.stdout.write(self.style.SUCCESS('Sample data seeded successfully!'))
