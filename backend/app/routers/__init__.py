"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。

trace 路由必须排在 resource 之前注册：它提供 /api/trace/... 下的
溯源关联查询与复核/撤回动作，先匹配可避免被通用动态路径拦截。
"""
from app.routers import resource, trace

ROUTERS = [trace, resource]
