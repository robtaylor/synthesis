// Clock gates that are modelled with a register on the falling edge, as in some vendor libraries.
module modelled_gate (
    input logic te_i,
    input logic e_i,
    input logic clk_i,
    output logic clk_o
);
    logic held;
    always_ff @(negedge clk_i) held <= te_i | e_i;
    assign clk_o = clk_i & held;
endmodule

// The same, but its enable changes on the falling edge in one use. A real clock gate would let that through at once.
module late_gate (
    input logic e_i,
    input logic clk_i,
    output logic clk_o
);
    logic held;
    always_ff @(negedge clk_i) held <= e_i;
    assign clk_o = clk_i & held;
endmodule

// Gets the gated clock as data, if the module is kept.
module counter (
    input logic clk_i,
    input logic rst_ni,
    input logic [3:0] step_i,
    output logic [3:0] count_o
);
    always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) count_o <= '0;
        else count_o <= count_o + step_i;
    end
endmodule

// Has a clock gate of its own, and can be kept with it.
module gated_counter (
    input logic clk_i,
    input logic rst_ni,
    input logic en_i,
    input logic [3:0] step_i,
    output logic [3:0] count_o
);
    logic clk;
    modelled_gate u_gate (.te_i(1'b0), .e_i(en_i), .clk_i, .clk_o(clk));
    counter u_count (.clk_i(clk), .rst_ni, .step_i, .count_o);
endmodule

// Has a clock that's also data, so the gated clock goes in as data.
module clock_reader (
    input logic clk_i,
    input logic clk_gated_i,
    input logic rst_ni,
    input logic [3:0] step_i,
    output logic level_o,
    output logic [3:0] count_o
);
    assign level_o = clk_gated_i & step_i[0];
    counter u_count (.clk_i(clk_gated_i), .rst_ni, .step_i, .count_o);
endmodule

// The register is read as data, and two ANDs share it. Behind them are both edges, an array and an inverted clock.
module shared_gate (
    input logic clk_i,
    input logic rst_ni,
    input logic en_i,
    input logic [3:0] step_i,
    output logic held_o,
    output logic [3:0] rise_o,
    output logic [3:0] fall_o,
    output logic [3:0] other_o
);
    logic held, clk_a, clk_b;
    logic bits [2];
    always_ff @(negedge clk_i) held <= en_i;
    assign held_o = held;
    assign clk_a = clk_i & held;
    assign clk_b = held & clk_i;
    always_ff @(posedge clk_a or negedge rst_ni) begin
        if (!rst_ni) rise_o <= '0;
        else rise_o <= rise_o ^ step_i;
    end
    always_ff @(negedge clk_a or negedge rst_ni) begin
        if (!rst_ni) fall_o <= '0;
        else fall_o <= rise_o;
    end
    always_ff @(posedge clk_b or negedge rst_ni) begin
        if (!rst_ni) begin
            bits[0] <= 1'b0;
            bits[1] <= 1'b0;
        end else begin
            bits[0] <= step_i[0];
            bits[1] <= bits[0] ^ step_i[1];
        end
    end
    assign other_o = {2'b10, bits[1], bits[0]};
endmodule

module modelled_gates (
    input logic clk_i,
    input logic rst_ni,
    input logic en_i,
    input logic [3:0] step_i,
    output logic [3:0] a_o,
    output logic [3:0] b_o,
    output logic [3:0] c_o,
    output logic [3:0] d_o,
    output logic [3:0] e_o,
    output logic [3:0] f_o,
    output logic [3:0] g_o,
    output logic held_o,
    output logic [3:0] rise_o,
    output logic [3:0] fall_o,
    output logic [3:0] other_o,
    output logic level_o,
    output logic [3:0] h_o
);
    logic en, en_late, clk_a, clk_b, clk_c, clk_d;
    always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) en <= 1'b0;
        else en <= en_i;
    end
    always_ff @(negedge clk_i or negedge rst_ni) begin
        if (!rst_ni) en_late <= 1'b0;
        else en_late <= en_i;
    end
    modelled_gate u_a (.te_i(1'b0), .e_i(en), .clk_i, .clk_o(clk_a));
    late_gate u_b (.e_i(en), .clk_i, .clk_o(clk_b));
    late_gate u_c (.e_i(en_late), .clk_i, .clk_o(clk_c));
    // Behind another one.
    modelled_gate u_d (.te_i(1'b0), .e_i(a_o[0]), .clk_i(clk_a), .clk_o(clk_d));
    counter u_count_a (.clk_i(clk_a), .rst_ni, .step_i, .count_o(a_o));
    counter u_count_b (.clk_i(clk_b), .rst_ni, .step_i, .count_o(b_o));
    counter u_count_c (.clk_i(clk_c), .rst_ni, .step_i, .count_o(c_o));
    counter u_count_d (.clk_i(clk_d), .rst_ni, .step_i, .count_o(d_o));
    gated_counter u_e (.clk_i, .rst_ni, .en_i(en), .step_i, .count_o(e_o));
    gated_counter u_f (.clk_i, .rst_ni, .en_i(en_i & a_o[1]), .step_i(~step_i), .count_o(f_o));
    shared_gate u_shared (.clk_i, .rst_ni, .en_i(en), .step_i, .held_o, .rise_o, .fall_o, .other_o);

    // The enable is reset by a register on the falling edge, so it changes while the clock is low.
    logic clear_n, en_cleared, clk_g;
    always_ff @(negedge clk_i or negedge rst_ni) begin
        if (!rst_ni) clear_n <= 1'b0;
        else clear_n <= en_i;
    end
    always_ff @(posedge clk_i or negedge clear_n) begin
        if (!clear_n) en_cleared <= 1'b0;
        else en_cleared <= 1'b1;
    end
    late_gate u_g (.e_i(en_cleared), .clk_i, .clk_o(clk_g));
    counter u_count_g (.clk_i(clk_g), .rst_ni, .step_i, .count_o(g_o));

    logic clk_h;
    modelled_gate u_h (.te_i(1'b0), .e_i(en), .clk_i, .clk_o(clk_h));
    clock_reader u_reader (.clk_i, .clk_gated_i(clk_h), .rst_ni, .step_i, .level_o, .count_o(h_o));
endmodule
