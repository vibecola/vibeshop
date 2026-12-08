
import asyncio
import os
import sys

# Add project root to python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import connect_db
from app.models import CategoryCreate, ProductCreate
from app.repositories.categories import CategoryRepository
from app.repositories.products import ProductRepository


async def main():
    print("Connecting to database...")
    pool = await connect_db()
    
    product_repo = ProductRepository(pool)
    category_repo = CategoryRepository(pool)
    
    try:
        print("Creating test data...")
        # Create Parent Category
        parent_cat = await category_repo.create(CategoryCreate(name="V_Parent", slug="v-parent"))
        print(f"Created Parent Category: {parent_cat['id']}")
        
        # Create Child Category
        child_cat = await category_repo.create(CategoryCreate(name="V_Child", slug="v-child", parent_id=parent_cat['id']))
        print(f"Created Child Category: {child_cat['id']}")
        
        # Create Product in Parent
        prod_parent = await product_repo.create(ProductCreate(
            name="Prod Parent", 
            slug="prod-parent", 
            category_id=parent_cat['id'],
            company_id=1, # Assuming company 1 exists, usually admin/default
            is_active=True
        ))
        print(f"Created Product in Parent: {prod_parent['id']}")
        
        # Create Product in Child
        prod_child = await product_repo.create(ProductCreate(
            name="Prod Child", 
            slug="prod-child", 
            category_id=child_cat['id'],
            company_id=1,
            is_active=True
        ))
        print(f"Created Product in Child: {prod_child['id']}")
        
        # Verify: Get products for Parent Category
        print(f"\nFetching products for Category ID {parent_cat['id']}...")
        products = await product_repo.get_products(category_id=parent_cat['id'])
        
        product_ids = [p['id'] for p in products]
        print(f"Found products: {product_ids}")
        
        found_parent = prod_parent['id'] in product_ids
        found_child = prod_child['id'] in product_ids
        
        print(f"Found Parent Product: {found_parent}")
        print(f"Found Child Product: {found_child}")
        
        if found_parent and found_child:
            print("\nSUCCESS: Recursive retrieval works!")
        elif found_parent and not found_child:
            print("\nFAILURE: Child product not found. Recursive retrieval is MISSING.")
        else:
            print("\nFAILURE: Unexpected result.")

        # Cleanup
        print("\nCleaning up...")
        await product_repo.delete(prod_parent['id'])
        await product_repo.delete(prod_child['id'])
        await category_repo.delete(child_cat['id'])
        await category_repo.delete(parent_cat['id'])
        
    except Exception as e:
        print(f"\nERROR: {e}")
    finally:
        await pool.close()

if __name__ == "__main__":
    asyncio.run(main())
