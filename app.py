"""独立的全市场与板块页面，板块扫描可直接访问 /sectors。"""

import streamlit as st

st.navigation(
    [
        st.Page("stock_scanner/ui/pages/market.py", title="全市场扫描", default=True),
        st.Page("stock_scanner/ui/pages/sectors.py", title="板块扫描", url_path="sectors"),
    ]
).run()
