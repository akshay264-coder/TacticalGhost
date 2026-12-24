import React from 'react';
import {
  Activity,
  GitCompare,
  Sparkles,
  Compass,
  Users,
  BrainCircuit,
  FileText,
  Database,
  ArrowRight,
  ShieldCheck,
  CheckCircle2,
  Clock,
  Layers,
  BarChart3,
  Flame,
  FileCheck2,
  ExternalLink,
  Film,
  UploadCloud,
  Crosshair,
  Video
} from 'lucide-react';

interface MainDashboardProps {
  onNavigate: (mode: 'dashboard' | 'video' | 'video-lab' | 'cross-goal' | 'single' | 'comparison' | 'patterns' | 'opponent' | 'scouting' | 'coach' | 'reports') => void;
  sequencesCount?: number;
}

export const MainDashboard: React.FC<MainDashboardProps> = ({
  onNavigate,
  sequencesCount = 7
}) => {
  return (
    <div className="flex flex-col space-y-8 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      {/* Primary Hero Section: Video Intelligence First */}
      <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-2xl p-6 sm:p-8 shadow-sm relative overflow-hidden">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div className="max-w-3xl">
            <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full bg-[#FEF3E8] border border-[#FCD8B3] text-[#F28C28] text-xs font-semibold mb-3">
              <Sparkles className="w-3.5 h-3.5" />
              <span>Phase 21 • Video-to-Tracking Intelligence Engine</span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight text-[#171717]">
              See the Game Beyond the Ball.
            </h1>
            <p className="mt-2 text-sm sm:text-base text-[#525252] leading-relaxed">
              Upload tactical or broadcast football video, extract player and ball tracking coordinates using computer vision,
              project them onto a 105m × 68m FIFA pitch, and run TacticalGhost spatiotemporal pitch control, pressing, and space creation models.
            </p>
            <div className="mt-4 flex flex-wrap items-center gap-4 text-xs text-[#525252]">
              <div className="flex items-center space-x-1.5 font-medium">
                <CheckCircle2 className="w-4 h-4 text-[#F28C28]" />
                <span>Tactical & Broadcast Footage</span>
              </div>
              <div className="flex items-center space-x-1.5 font-medium">
                <CheckCircle2 className="w-4 h-4 text-[#F28C28]" />
                <span>Zero Data Fabrication</span>
              </div>
              <div className="flex items-center space-x-1.5 font-medium">
                <CheckCircle2 className="w-4 h-4 text-[#F28C28]" />
                <span>Planar Homography Calibration</span>
              </div>
              <div className="flex items-center space-x-1.5 font-medium">
                <CheckCircle2 className="w-4 h-4 text-[#F28C28]" />
                <span>4 Epistemic Evidence Tiers</span>
              </div>
            </div>
          </div>

          <div className="flex flex-col sm:flex-row lg:flex-col gap-3 min-w-[240px]">
            <button
              onClick={() => onNavigate('video-lab')}
              className="inline-flex items-center justify-center space-x-2 px-6 py-3.5 rounded-xl bg-[#F28C28] hover:bg-[#E07B18] text-white font-bold text-sm shadow-sm transition active:scale-[0.98]"
            >
              <UploadCloud className="w-5 h-5" />
              <span>Upload Match Video</span>
            </button>
            <button
              onClick={() => onNavigate('single')}
              className="inline-flex items-center justify-center space-x-2 px-5 py-2.5 rounded-xl bg-white hover:bg-[#FAF7F2] border border-[#E5E0D8] text-[#171717] font-semibold text-sm transition"
            >
              <Activity className="w-4 h-4 text-[#F28C28]" />
              <span>Explore Sample Matches</span>
            </button>
          </div>
        </div>
      </div>

      {/* Dataset & Provenance Section */}
      <div className="bg-white border border-[#E5E0D8] rounded-2xl p-6 shadow-sm">
        <div className="flex items-center justify-between pb-4 border-b border-[#E5E0D8] mb-5">
          <div className="flex items-center space-x-3">
            <div className="p-2 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#F28C28]">
              <Database className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-[#171717]">Loaded Datasets & Telemetry Provenance</h2>
              <p className="text-xs text-[#525252]">Active official tracking datasets synchronized with event streams</p>
            </div>
          </div>
          <span className="text-xs font-semibold px-2.5 py-1 rounded-md bg-[#FEF3E8] text-[#F28C28] border border-[#FCD8B3]">
            Curated 25 Hz Tracking
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="p-4 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8]">
            <div className="flex items-center justify-between text-xs text-[#525252] mb-1">
              <span className="font-semibold uppercase tracking-wider">Primary Match</span>
              <span className="px-2 py-0.5 rounded bg-white text-[#171717] font-bold border border-[#E5E0D8]">Game 1</span>
            </div>
            <div className="text-sm font-bold text-[#171717] mt-1">Metrica Sports Open Dataset 1</div>
            <p className="text-xs text-[#525252] mt-1">
              Full 90-minute optical tracking stream with 14 Home & 11 Away outfield players + ball coordinates.
            </p>
            <div className="mt-3 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-[11px] text-[#525252]">
              <span>Sample Rate: 25 fps</span>
              <span className="font-semibold text-[#171717]">145,000+ Frames</span>
            </div>
          </div>

          <div className="p-4 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8]">
            <div className="flex items-center justify-between text-xs text-[#525252] mb-1">
              <span className="font-semibold uppercase tracking-wider">Validation Match</span>
              <span className="px-2 py-0.5 rounded bg-white text-[#171717] font-bold border border-[#E5E0D8]">Game 2</span>
            </div>
            <div className="text-sm font-bold text-[#171717] mt-1">Metrica Sports Open Dataset 2</div>
            <p className="text-xs text-[#525252] mt-1">
              Independent secondary match used for multi-match tactical DNA verification, compatibility scoring, and drift.
            </p>
            <div className="mt-3 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-[11px] text-[#525252]">
              <span>Sample Rate: 25 fps</span>
              <span className="font-semibold text-[#171717]">Distinct Teams</span>
            </div>
          </div>

          <div className="p-4 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8]">
            <div className="flex items-center justify-between text-xs text-[#525252] mb-1">
              <span className="font-semibold uppercase tracking-wider">Pitch Dimensions</span>
              <span className="px-2 py-0.5 rounded bg-white text-[#171717] font-bold border border-[#E5E0D8]">FIFA Std</span>
            </div>
            <div className="text-sm font-bold text-[#171717] mt-1">105.0 m × 68.0 m Pitch Coordinate Grid</div>
            <p className="text-xs text-[#525252] mt-1">
              Normalized origin (0,0) at bottom-left corner flag; metric coordinates mapped to FIFA standard pitch boundaries.
            </p>
            <div className="mt-3 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-[11px] text-[#525252]">
              <span>Zone 14 & Half-Spaces</span>
              <span className="font-semibold text-[#171717]">Kinematics Calibrated</span>
            </div>
          </div>
        </div>
      </div>

      {/* Analytical Modules Grid */}
      <div>
        <div className="mb-4">
          <h2 className="text-lg font-bold text-[#171717]">Core Tactical Intelligence Disciplines</h2>
          <p className="text-xs text-[#525252]">
            Comprehensive spatiotemporal capabilities spanning video tracking, match analysis, player scouting, and coaching strategy
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          {/* Card: Video Mistake Lab */}
          <div
            onClick={() => onNavigate('video-lab')}
            className="group p-5 rounded-2xl bg-white border border-[#FCD8B3] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FEF3E8] border border-[#FCD8B3] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <Video className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Video Mistake Lab
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                Upload a clip, select your Home Team jersey colour, and inspect synced video + pitch goal mistakes with Ghost fixes.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>Open Video Lab</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Cross-Goal Analytics */}
          <div
            onClick={() => onNavigate('cross-goal')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FEF3E8] border border-[#FCD8B3] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <BarChart3 className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Cross-Goal Intelligence
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                SQLite-backed rankings of the most costly mistakes, escape patterns, Ghost Fix savings, and CSV export.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>View Analytics</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Video Mistake Lab */}
          <div
            onClick={() => onNavigate('video-lab')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FEF3E8] border border-[#FCD8B3] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <Film className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Video Intelligence Engine
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                Upload raw video, extract player and ball trajectories, calibrate pitch homography, and analyze tactical patterns.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>Process Video</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Match Pitch */}
          <div
            onClick={() => onNavigate('single')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <Activity className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Match Intelligence & Pitch Control
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                2D tactical pitch with continuous Spearman pitch control surface, kinematic vectors, and passing lanes.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>Launch Canvas</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Sequence Comparison */}
          <div
            onClick={() => onNavigate('comparison')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <GitCompare className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Sequence Comparison
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                Dual-pitch comparison with synchronized scrubbing and spatiotemporal differential metrics.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>Compare Sequences</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Commercial Patterns */}
          <div
            onClick={() => onNavigate('patterns')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <Sparkles className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Commercial Pattern Intelligence
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                Automated detection of recurring attacking overloads, pressing traps, and coach game plans.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>View Patterns</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Opponent Intelligence */}
          <div
            onClick={() => onNavigate('opponent')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <Compass className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Opponent Analysis Engine
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                Multi-match tactical DNA profiling, progression channel biases, and systemic weaknesses.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>Analyze Opponent</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Player Scouting */}
          <div
            onClick={() => onNavigate('scouting')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <Users className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Player Scouting & Recruitment
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                9-archetype tactical role classification, candidate ranking, similarity search, and 14-metric radars.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>Scout Players</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Coach Decision Support */}
          <div
            onClick={() => onNavigate('coach')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <BrainCircuit className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Coach Decision Support
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                Formation compatibility planner, opponent exploitation matrix, scenario lab, and in-game alerts.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>Formulate Strategy</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>

          {/* Card: Reporting Centre */}
          <div
            onClick={() => onNavigate('reports')}
            className="group p-5 rounded-2xl bg-white border border-[#E5E0D8] hover:border-[#F28C28] hover:shadow-md transition cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="w-10 h-10 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#F28C28] flex items-center justify-center mb-3 group-hover:scale-105 transition">
                <FileText className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-[#171717] group-hover:text-[#F28C28] transition">
                Professional Reporting Centre
              </h3>
              <p className="text-xs text-[#525252] mt-1.5 leading-relaxed">
                8 structured report templates exported as responsive HTML, print-ready vector A4 PDF, and JSON.
              </p>
            </div>
            <div className="mt-4 pt-3 border-t border-[#E5E0D8] flex items-center justify-between text-xs font-semibold text-[#F28C28]">
              <span>Generate Reports</span>
              <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition" />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
