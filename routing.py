"""Per-drawing review suggestions. Geometry is never appended to approved KX."""

def propose(rows,radio,cables,extent,window,cfg,draft,warnings):
    review, texts = draft.curves, draft.texts
    # An inferred room outlet is useful for simulation only. Never mutate formal sources.
    sources = list(draft.sources)
    if cfg['保留馈线'] and cfg.get('桥架补线建议',True) and radio.symbols:
        from trunk import suggest,nearby_branches,room_feeder,splitter_branches,tray_segments
        area=extent if window is None else extent.intersection(window)
        trays=tray_segments(rows,cfg,area)
        leads=room_feeder(rows,radio,cables,cfg,area,sources,trays=trays)
        branches=nearby_branches(radio,cables,area)
        split=splitter_branches(rows,radio,[*cables,*branches],cfg,area,trays=trays)
        hints=suggest(rows,radio,[*cables,*leads,*split],cfg,area,trays=trays)
        for x,y in draft.sources:
            texts.append(('RV_SOURCE',x-3200,y+320,230,0,'已标信源出线','RF_SOURCE'))
        for x,y in sources[len(draft.sources):]:
            draft.points.append(('RV_SOURCE', x, y))
            texts.append(('RV_SOURCE',x-3200,y+320,230,0,'推测信源（确认后将点移入 RF_SOURCE）','RV_SOURCE'))
            warnings.append(f'通信复核  信源为推测点 X={x:g} Y={y:g}，请在 CAD 确认。')
        review.extend(('RV_KX_SUGGEST',l,'设备室','信源出线候选') for l in leads)
        warnings.append('通信端口  信源出线建议 %d 条'%len(leads))
        review.extend(('RV_KX_BRANCH',l,'L型端','天线支线候选') for l in branches)
        warnings.append('通信端口  天线支线建议 %d 条  RV_KX_BRANCH'%len(branches))
        review.extend(('RV_KX_SUGGEST',l,'桥架','主馈线候选') for l in hints)
        from supply import extend,as_devices
        from network_check import audit as signal_audit,report
        base=[*cables,*leads,*hints,*branches]
        extra=split+extend(rows,radio,base+split,sources,cfg,area,trays=trays)
        review.extend(('RV_KX_ROUTE',l,'沿桥架推算','全图建议') for l in extra)
        if sources:
            devices=as_devices(radio)
            reached,conflicts=signal_audit(devices,base+extra,sources)
            for idx,sym in enumerate(devices):
                if idx not in reached:
                    circle=sym.loop.centroid.buffer(535,quad_segs=12).exterior
                    review.append(('RV_UNLINKED',circle,sym.kind,'端口冲突' if idx in conflicts else '未追到信源'))
            warnings.append('通信端口  假设采纳全部补线  '+report(devices,base+extra,sources,assessment=(reached,conflicts))[0])
        warnings.append('通信端口  沿桥架延伸 %d 条  RV_KX_ROUTE'%len(extra))
        warnings.append('桥架补线建议  %d 条  RV_KX_SUGGEST  审核后将选中的线改为 KX'%len(hints))
