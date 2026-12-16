	.include "MPlayDef.s"

	.equ	fixture_written_out_grp, voicegroup900
	.equ	fixture_written_out_pri, 0
	.equ	fixture_written_out_rev, reverb_set+50
	.equ	fixture_written_out_mvl, 100
	.equ	fixture_written_out_key, 0
	.equ	fixture_written_out_tbs, 1
	.equ	fixture_written_out_exg, 1
	.equ	fixture_written_out_cmp, 1

	.section .rodata
	.global	fixture_written_out
	.align	2

@**************** Track 1 (Midi-Chn.1) ****************@

fixture_written_out_1:
	.byte	KEYSH , fixture_written_out_key+0
@ 000   ----------------------------------------
@ 001   ----------------------------------------
	.byte	TEMPO , 126*fixture_written_out_tbs/2
	.byte		VOICE , 73
	.byte		BENDR , 12
	.byte		LFOS  , 44
	.byte		PAN   , c_v+0
	.byte		VOL   , 110*fixture_written_out_mvl/mxv
	.byte		XCMD  , xIECV , 12
	.byte		XCMD  , xIECL , 8
	.byte	W96
fixture_written_out_1_B1:
@ 002   ----------------------------------------
	.byte		VOL   , 100*fixture_written_out_mvl/mxv
	.byte		MOD   , 0
	.byte		N10   , Gn3 , v100
	.byte	W12
	.byte		N10   , Bn3 , v088
	.byte	W12
	.byte		N10   , Dn4 , v100
	.byte	W12
	.byte		N10   , Gn4 , v112
	.byte	W12
	.byte		N10   , Fs4 , v096
	.byte	W12
	.byte		N10   , Dn4 , v088
	.byte	W12
	.byte		MOD   , 6
	.byte	W06
	.byte		VOL   , 84*fixture_written_out_mvl/mxv
	.byte	W06
	.byte		VOL   , 60*fixture_written_out_mvl/mxv
	.byte	W12
@ 003   ----------------------------------------
	.byte		VOL   , 100*fixture_written_out_mvl/mxv
	.byte		MOD   , 0
	.byte		N10   , Gn3 , v100
	.byte	W12
	.byte		N10   , Bn3 , v088
	.byte	W12
	.byte		N10   , Dn4 , v100
	.byte	W12
	.byte		N10   , Gn4 , v112
	.byte	W12
	.byte		N10   , Fs4 , v096
	.byte	W12
	.byte		N10   , Dn4 , v088
	.byte	W12
	.byte		MOD   , 6
	.byte	W06
	.byte		VOL   , 84*fixture_written_out_mvl/mxv
	.byte	W06
	.byte		VOL   , 60*fixture_written_out_mvl/mxv
	.byte	W12
@ 004   ----------------------------------------
	.byte		VOL   , 100*fixture_written_out_mvl/mxv
	.byte		MOD   , 0
	.byte		N10   , Gn3 , v100
	.byte	W12
	.byte		N10   , Bn3 , v088
	.byte	W12
	.byte		N10   , Dn4 , v100
	.byte	W12
	.byte		N10   , Gn4 , v112
	.byte	W12
	.byte		N10   , Fs4 , v096
	.byte	W12
	.byte		N10   , Dn4 , v088
	.byte	W12
	.byte		MOD   , 6
	.byte	W06
	.byte		VOL   , 84*fixture_written_out_mvl/mxv
	.byte	W06
	.byte		VOL   , 60*fixture_written_out_mvl/mxv
	.byte	W12
@ 005   ----------------------------------------
	.byte		VOICE , 48
	.byte		N72   , Cn4 , v104, gtp3
	.byte	W24
	.byte		BEND  , c_v+8
	.byte	W24
	.byte		BEND  , c_v+0
	.byte	W48
@ 006   ----------------------------------------
	.byte		VOICE , 73
	.byte		VOL   , 100*fixture_written_out_mvl/mxv
	.byte		MOD   , 0
	.byte		N10   , Gn3 , v100
	.byte	W12
	.byte		N10   , Bn3 , v088
	.byte	W12
	.byte		N10   , Dn4 , v100
	.byte	W12
	.byte		N10   , Gn4 , v112
	.byte	W12
	.byte		N10   , Fs4 , v096
	.byte	W12
	.byte		N10   , Dn4 , v088
	.byte	W12
	.byte		MOD   , 6
	.byte	W06
	.byte		VOL   , 84*fixture_written_out_mvl/mxv
	.byte	W06
	.byte		VOL   , 60*fixture_written_out_mvl/mxv
	.byte	W12
@ 007   ----------------------------------------
	.byte	TEMPO , 96*fixture_written_out_tbs/2
	.byte		TIE   , Gn3 , v100
	.byte	W96
@ 008   ----------------------------------------
	.byte	W54
	.byte		EOT   , Gn3 
	.byte	W42
	.byte	GOTO
	 .word	fixture_written_out_1_B1
fixture_written_out_1_B2:
@ 009   ----------------------------------------
	.byte	FINE

@**************** Track 2 (Midi-Chn.2) ****************@

fixture_written_out_2:
	.byte	KEYSH , fixture_written_out_key+0
@ 000   ----------------------------------------
	.byte		VOICE , 35
	.byte		PAN   , c_v-24
	.byte		VOL   , 96*fixture_written_out_mvl/mxv
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		N09   , Gn2 , v100
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		PAN   , c_v-24
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		N09   , Gn2 , v100
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
fixture_written_out_2_B1:
@ 001   ----------------------------------------
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		N09   , Gn2 , v100
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		PAN   , c_v+24
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		N09   , Gn2 , v100
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
@ 002   ----------------------------------------
	.byte		N09   , Cn2 , v112
	.byte	W12
	.byte		N09   , Cn2 , v092
	.byte	W12
	.byte		N09   , Cn3 , v100
	.byte	W12
	.byte		N09   , Cn2 , v092
	.byte	W12
	.byte		PAN   , c_v-24
	.byte		N09   , Cn2 , v112
	.byte	W12
	.byte		N09   , Cn2 , v092
	.byte	W12
	.byte		N09   , Cn3 , v100
	.byte	W12
	.byte		N09   , Cn2 , v092
	.byte	W12
@ 003   ----------------------------------------
	.byte		N09   , Dn2 , v112
	.byte	W12
	.byte		N09   , Dn2 , v092
	.byte	W12
	.byte		N09   , Dn3 , v100
	.byte	W12
	.byte		N09   , Dn2 , v092
	.byte	W12
	.byte		PAN   , c_v+24
	.byte		N09   , Dn2 , v112
	.byte	W12
	.byte		N09   , Dn2 , v092
	.byte	W12
	.byte		N09   , Dn3 , v100
	.byte	W12
	.byte		N09   , Dn2 , v092
	.byte	W12
@ 004   ----------------------------------------
	.byte		N09   , An1 , v112
	.byte	W12
	.byte		N09   , An1 , v092
	.byte	W12
	.byte		N09   , An2 , v100
	.byte	W12
	.byte		N09   , An1 , v092
	.byte	W12
	.byte		PAN   , c_v-24
	.byte		N09   , An1 , v112
	.byte	W12
	.byte		N09   , An1 , v092
	.byte	W12
	.byte		N09   , An2 , v100
	.byte	W12
	.byte		N09   , An1 , v092
	.byte	W12
@ 005   ----------------------------------------
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		N09   , Gn2 , v100
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		PAN   , c_v+24
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		N09   , Gn2 , v100
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
@ 006   ----------------------------------------
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		N09   , Gn2 , v100
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		PAN   , c_v-24
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
	.byte		N09   , Gn2 , v100
	.byte	W12
	.byte		N09   , Gn1 , v092
	.byte	W12
@ 007   ----------------------------------------
	.byte		N09   , Dn1 , v112
	.byte	W12
	.byte		N09   , Dn1 , v092
	.byte	W12
	.byte		N09   , Dn2 , v100
	.byte	W12
	.byte		N09   , Dn1 , v092
	.byte	W12
	.byte		PAN   , c_v+24
	.byte		N09   , Dn1 , v112
	.byte	W12
	.byte		N09   , Dn1 , v092
	.byte	W12
	.byte		N09   , Dn2 , v100
	.byte	W12
	.byte		N09   , Dn1 , v092
	.byte	W12
	.byte	GOTO
	 .word	fixture_written_out_2_B1
fixture_written_out_2_B2:
@ 008   ----------------------------------------
	.byte	FINE

@******************************************************@
	.align	2

fixture_written_out:
	.byte	2	@ NumTrks
	.byte	0	@ NumBlks
	.byte	fixture_written_out_pri	@ Priority
	.byte	fixture_written_out_rev	@ Reverb.

	.word	fixture_written_out_grp

	.word	fixture_written_out_1
	.word	fixture_written_out_2

	.end
