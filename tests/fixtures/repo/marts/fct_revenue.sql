-- finance definition
with orders as (select * from {{ ref('stg_orders') }})
select
  order_month,
  sum(amount) as revenue,
  count(distinct customer_id) as active_customers
from orders
where status = 'completed'
  and is_test = false
group by 1
