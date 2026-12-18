/* exec dashboard */
select
  date_trunc('month', created_at) as month,
  SUM(amount)   AS Revenue,
  count(customer_id) as active_customers,
  avg(amount) as aov
from analytics.orders
where status in ('completed','refunded')
group by 1;
