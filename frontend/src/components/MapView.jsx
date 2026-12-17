import { CircleMarker, MapContainer, Marker, TileLayer, Tooltip, useMap, useMapEvents } from 'react-leaflet'
import L from 'leaflet'
import { useEffect } from 'react'

const destIcon = L.divIcon({ className: 'dest-pin', html: '<span>&#9873;</span>', iconSize: [28, 28], iconAnchor: [6, 26] })

function colorFor(n) {
  if (n === 0) return '#c62828'
  if (n <= 3) return '#ef8f00'
  return '#2e7d32'
}

function ClickToSet({ onPick }) {
  useMapEvents({ click: (e) => onPick?.({ lat: e.latlng.lat, lon: e.latlng.lng }) })
  return null
}

function Recenter({ center }) {
  const map = useMap()
  useEffect(() => { if (center) map.setView([center.lat, center.lon]) }, [center?.lat, center?.lon]) // eslint-disable-line
  return null
}

// count = which number to color stations by: 'bikes' when looking for a bike, 'docks' when docking
export default function MapView({ center, me, stations, count, destination, onPickDestination, highlight, follow }) {
  return (
    <MapContainer center={[center.lat, center.lon]} zoom={15} className="map" zoomControl={false}>
      <TileLayer
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
      />
      <ClickToSet onPick={onPickDestination} />
      {follow && <Recenter center={me} />}
      {stations.map((s) => (
        <CircleMarker
          key={s.station_id}
          center={[s.lat, s.lon]}
          radius={highlight?.has(s.station_id) ? 11 : 7}
          pathOptions={{ color: '#fff', weight: 2, fillColor: colorFor(s[count]), fillOpacity: 0.95 }}
        >
          <Tooltip>{s.name}: {s.bikes} bikes, {s.docks} docks</Tooltip>
        </CircleMarker>
      ))}
      {me && <CircleMarker center={[me.lat, me.lon]} radius={8} pathOptions={{ color: '#fff', weight: 3, fillColor: '#0b6cbd', fillOpacity: 1 }} />}
      {destination && <Marker position={[destination.lat, destination.lon]} icon={destIcon} />}
    </MapContainer>
  )
}
