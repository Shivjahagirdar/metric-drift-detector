select
  week,
  sum(case when status = 'completed' then amount else 0 end) as gross_revenue,
  avg(amount) as aov
from orders
where status in ('completed','refunded')
group by 1
