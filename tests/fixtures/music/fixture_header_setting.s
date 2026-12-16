	.include "MPlayDef.s"

	.equ	fixture_header_setting_grp, voicegroup900
	.equ	fixture_header_setting_pri, 0
	.equ	fixture_header_setting_rev, reverb_set+50
	.equ	fixture_header_setting_mvl, 100
	.equ	fixture_header_setting_key, 0
	.equ	fixture_header_setting_tbs, 1
	.equ	fixture_header_setting_exg, 0
	.equ	fixture_header_setting_cmp, 1

	.section .rodata
	.global	fixture_header_setting
	.align	2

@**************** Track 1 (Midi-Chn.1) ****************@

fixture_header_setting_1:
	.byte	KEYSH , fixture_header_setting_key+0
@ 000   ----------------------------------------
	.byte	TEMPO , 126*fixture_header_setting_tbs/2
	.byte		VOICE , 73
	.byte		BENDR , 12
	.byte		LFOS  , 44
	.byte		PAN   , c_v+0
	.byte		VOL   , 110*fixture_header_setting_mvl/mxv
	.byte		XCMD  , xIECV , 12
	.byte		        xIECL , 8
	.byte	W96
fixture_header_setting_1_B1:
@ 001   ----------------------------------------
fixture_header_setting_1_001:
	.byte		VOL   , 100*fixture_header_setting_mvl/mxv
	.byte		MOD   , 0
	.byte		N10   , Gn3 , v100
	.byte	W12
	.byte		        Bn3 , v088
	.byte	W12
	.byte		        Dn4 , v100
	.byte	W12
	.byte		        Gn4 , v112
	.byte	W12
	.byte		        Fs4 , v096
	.byte	W12
	.byte		        Dn4 , v088
	.byte	W12
	.byte		MOD   , 6
	.byte	W06
	.byte		VOL   , 84*fixture_header_setting_mvl/mxv
	.byte	W06
	.byte		        60*fixture_header_setting_mvl/mxv
	.byte	W12
	.byte	PEND
@ 002   ----------------------------------------
	.byte	PATT
	 .word	fixture_header_setting_1_001
@ 003   ----------------------------------------
	.byte	PATT
	 .word	fixture_header_setting_1_001
@ 004   ----------------------------------------
	.byte		VOICE , 48
	.byte		N72   , Cn4 , v104, gtp3
	.byte	W24
	.byte		BEND  , c_v+8
	.byte	W24
	.byte		        c_v+0
	.byte	W48
@ 005   ----------------------------------------
	.byte		VOICE , 73
	.byte		VOL   , 100*fixture_header_setting_mvl/mxv
	.byte		MOD   , 0
	.byte		N10   , Gn3 , v100
	.byte	W12
	.byte		        Bn3 , v088
	.byte	W12
	.byte		        Dn4 , v100
	.byte	W12
	.byte		        Gn4 , v112
	.byte	W12
	.byte		        Fs4 , v096
	.byte	W12
	.byte		        Dn4 , v088
	.byte	W12
	.byte		MOD   , 6
	.byte	W06
	.byte		VOL   , 84*fixture_header_setting_mvl/mxv
	.byte	W06
	.byte		        60*fixture_header_setting_mvl/mxv
	.byte	W12
@ 006   ----------------------------------------
	.byte	TEMPO , 96*fixture_header_setting_tbs/2
	.byte		TIE   , Gn3 , v100
	.byte	W96
@ 007   ----------------------------------------
	.byte	W54
	.byte		EOT   
	.byte	W42
	.byte	GOTO
	 .word	fixture_header_setting_1_B1
fixture_header_setting_1_B2:
@ 008   ----------------------------------------
	.byte	FINE

@**************** Track 2 (Midi-Chn.2) ****************@

fixture_header_setting_2:
	.byte	KEYSH , fixture_header_setting_key+0
@ 000   ----------------------------------------
	.byte		VOICE , 35
	.byte		PAN   , c_v-24
	.byte		VOL   , 96*fixture_header_setting_mvl/mxv
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		        Gn2 , v100
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		PAN   , c_v-24
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		        Gn2 , v100
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
fixture_header_setting_2_B1:
@ 001   ----------------------------------------
fixture_header_setting_2_001:
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		        Gn2 , v100
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		PAN   , c_v+24
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		        Gn2 , v100
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte	PEND
@ 002   ----------------------------------------
	.byte		        Cn2 , v112
	.byte	W12
	.byte		        Cn2 , v092
	.byte	W12
	.byte		        Cn3 , v100
	.byte	W12
	.byte		        Cn2 , v092
	.byte	W12
	.byte		PAN   , c_v-24
	.byte		N09   , Cn2 , v112
	.byte	W12
	.byte		        Cn2 , v092
	.byte	W12
	.byte		        Cn3 , v100
	.byte	W12
	.byte		        Cn2 , v092
	.byte	W12
@ 003   ----------------------------------------
	.byte		        Dn2 , v112
	.byte	W12
	.byte		        Dn2 , v092
	.byte	W12
	.byte		        Dn3 , v100
	.byte	W12
	.byte		        Dn2 , v092
	.byte	W12
	.byte		PAN   , c_v+24
	.byte		N09   , Dn2 , v112
	.byte	W12
	.byte		        Dn2 , v092
	.byte	W12
	.byte		        Dn3 , v100
	.byte	W12
	.byte		        Dn2 , v092
	.byte	W12
@ 004   ----------------------------------------
	.byte		        An1 , v112
	.byte	W12
	.byte		        An1 , v092
	.byte	W12
	.byte		        An2 , v100
	.byte	W12
	.byte		        An1 , v092
	.byte	W12
	.byte		PAN   , c_v-24
	.byte		N09   , An1 , v112
	.byte	W12
	.byte		        An1 , v092
	.byte	W12
	.byte		        An2 , v100
	.byte	W12
	.byte		        An1 , v092
	.byte	W12
@ 005   ----------------------------------------
	.byte	PATT
	 .word	fixture_header_setting_2_001
@ 006   ----------------------------------------
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		        Gn2 , v100
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		PAN   , c_v-24
	.byte		N09   , Gn1 , v112
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
	.byte		        Gn2 , v100
	.byte	W12
	.byte		        Gn1 , v092
	.byte	W12
@ 007   ----------------------------------------
	.byte		        Dn1 , v112
	.byte	W12
	.byte		        Dn1 , v092
	.byte	W12
	.byte		        Dn2 , v100
	.byte	W12
	.byte		        Dn1 , v092
	.byte	W12
	.byte		PAN   , c_v+24
	.byte		N09   , Dn1 , v112
	.byte	W12
	.byte		        Dn1 , v092
	.byte	W12
	.byte		        Dn2 , v100
	.byte	W12
	.byte		        Dn1 , v092
	.byte	W12
	.byte	GOTO
	 .word	fixture_header_setting_2_B1
fixture_header_setting_2_B2:
@ 008   ----------------------------------------
	.byte	FINE

@******************************************************@
	.align	2

fixture_header_setting:
	.byte	2	@ NumTrks
	.byte	0	@ NumBlks
	.byte	fixture_header_setting_pri	@ Priority
	.byte	fixture_header_setting_rev	@ Reverb.

	.word	fixture_header_setting_grp

	.word	fixture_header_setting_1
	.word	fixture_header_setting_2

	.end
