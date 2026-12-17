"""CSS for the demo, in the style of booking apps: white cards, soft borders, one color per slot status."""

CSS = """
<style>
.block-container {padding-top: 3.5rem; max-width: 1400px;}
.brand {display:flex; align-items:center; gap:.6rem; margin-bottom:.2rem;}
.brand h1 {font-size:1.6rem; margin:0; padding:0;}
.subtitle {color:#6b7280; margin-bottom:1rem;}

.legend {display:flex; gap:.5rem; flex-wrap:wrap; margin:.25rem 0 1rem;}
.chip {padding:.15rem .6rem; border-radius:999px; font-size:.78rem; border:1px solid transparent;}

.week {display:grid; grid-template-columns:repeat(7, minmax(0, 1fr)); gap:.6rem;}
.day {background:rgba(127,127,127,.06); border-radius:12px; padding:.5rem; min-height:220px;}
.day.today {outline:2px solid #2563eb;}
.day-head {display:flex; justify-content:space-between; align-items:baseline; margin-bottom:.4rem;
           color:#6b7280; font-size:.8rem; text-transform:uppercase; letter-spacing:.04em;}
.day-head strong {font-size:1.2rem; color:inherit;}
.empty {color:#9ca3af; font-size:.8rem; text-align:center; padding-top:2rem;}

.card {border-radius:10px; padding:.45rem .55rem; margin-bottom:.45rem; border-left:4px solid; font-size:.82rem;}
.card .time {font-weight:600;}
.card .meta {opacity:.75; font-size:.74rem;}
.card .who {margin-top:.15rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}

.open      {background:#ecfdf5; border-color:#10b981; color:#065f46;}
.held      {background:#fffbeb; border-color:#f59e0b; color:#92400e;}
.booked    {background:#eff6ff; border-color:#3b82f6; color:#1e3a8a;}
.full      {background:#eef2ff; border-color:#6366f1; color:#312e81;}
.cancelled {background:#f3f4f6; border-color:#9ca3af; color:#6b7280; text-decoration:line-through;}
</style>
"""
