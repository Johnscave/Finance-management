from apps.finance.models import Category, Kind

DEFAULT_CATEGORIES = [
    ("Groceries", "#22C55E", Kind.EXPENSE),
    ("Food / Drinks", "#F97316", Kind.EXPENSE),
    ("Transportation", "#3B82F6", Kind.EXPENSE),
    ("Entertainment", "#A855F7", Kind.EXPENSE),
    ("Home", "#EAB308", Kind.EXPENSE),
    ("Shopping", "#EC4899", Kind.EXPENSE),
    ("Education", "#06B6D4", Kind.EXPENSE),
    ("Gifts", "#F43F5E", Kind.EXPENSE),
    ("Health", "#14B8A6", Kind.EXPENSE),
    ("Bills", "#64748B", Kind.EXPENSE),
    ("Income / Salary", "#10B981", Kind.INCOME),
    ("Savings", "#6366F1", Kind.SAVINGS),
]


def seed_default_categories(user) -> None:
    existing = set(Category.objects.filter(user=user).values_list("name", flat=True))
    Category.objects.bulk_create([
        Category(user=user, name=n, color=c, kind=k, is_default=True)
        for n, c, k in DEFAULT_CATEGORIES if n not in existing
    ])
