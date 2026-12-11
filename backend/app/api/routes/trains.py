from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, or_
from sqlalchemy.orm import aliased
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Station, Train, TrainRoute, TrainScheduleInventory
from app.schemas.trains import StationOut, TrainSearchResult
from app.services.availability_service import get_segment_availability

router = APIRouter(prefix="/api/trains", tags=["Trains & Search"])

@router.get("/stations", response_model=list[StationOut])
async def search_stations(
    q: str = Query("", description="Station code, name, or city"),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Station)
    if q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Station.code.ilike(pattern),
                Station.name.ilike(pattern),
                Station.city.ilike(pattern),
            )
        )
    stmt = stmt.order_by(Station.code).limit(25)
    result = await db.execute(stmt)
    return result.scalars().all()

@router.get("/search", response_model=list[TrainSearchResult])
async def search_trains(
    source: str = Query(..., min_length=2, max_length=10, description="Source station code e.g. SBC"),
    destination: str = Query(..., min_length=2, max_length=10, description="Destination station code e.g. NDLS"),
    travel_date: date = Query(..., description="YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
):
    src_code = source.strip().upper()
    dst_code = destination.strip().upper()

    if src_code == dst_code:
        raise HTTPException(status_code=400, detail="Source and destination stations cannot be the same")

    SrcStation = aliased(Station)
    DstStation = aliased(Station)
    SrcRoute = aliased(TrainRoute)
    DstRoute = aliased(TrainRoute)

    # Match trains where source stop_sequence < destination stop_sequence AND schedule exists for date
    stmt = (
        select(Train, SrcStation, SrcRoute, DstStation, DstRoute)
        .join(SrcRoute, SrcRoute.train_id == Train.id)
        .join(SrcStation, SrcRoute.station_id == SrcStation.id)
        .join(DstRoute, DstRoute.train_id == Train.id)
        .join(DstStation, DstRoute.station_id == DstStation.id)
        .join(
            TrainScheduleInventory,
            (TrainScheduleInventory.train_id == Train.id)
            & (TrainScheduleInventory.travel_date == travel_date),
        )
        .where(
            SrcStation.code == src_code,
            DstStation.code == dst_code,
            SrcRoute.stop_sequence < DstRoute.stop_sequence,
        )
        .distinct()
    )

    rows = (await db.execute(stmt)).all()
    search_results = []

    for train, src_st, src_rt, dst_st, dst_rt in rows:
        distance_km = dst_rt.distance_from_source_km - src_rt.distance_from_source_km
        duration_days = dst_rt.day_offset - src_rt.day_offset

        classes_avail = await get_segment_availability(
            db=db,
            train_id=train.id,
            travel_date=travel_date,
            from_seq=src_rt.stop_sequence,
            to_seq=dst_rt.stop_sequence,
            distance_km=distance_km,
            base_rate=train.base_fare_per_km,
        )

        search_results.append(
            TrainSearchResult(
                train_id=train.id,
                train_number=train.train_number,
                train_name=train.name,
                source_code=src_st.code,
                source_name=src_st.name,
                from_stop_seq=src_rt.stop_sequence,
                departure_time=src_rt.departure_time,
                dest_code=dst_st.code,
                dest_name=dst_st.name,
                to_stop_seq=dst_rt.stop_sequence,
                arrival_time=dst_rt.arrival_time,
                distance_km=distance_km,
                duration_days=duration_days,
                classes=classes_avail,
            )
        )

    return search_results
